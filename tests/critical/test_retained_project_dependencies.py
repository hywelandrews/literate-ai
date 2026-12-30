"""Immutable native observations and command-context drift; no SDK admission."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from literate_ai.adapters import retained_project_dependencies as dependencies
from literate_ai.adapters.dependencies import PortableHostDependencyObserver
from literate_ai.adapters.dependencies.types import (
    DependencyObservationError,
    HostDependencyObservation,
)
from literate_ai.adapters.lifecycle.standard_local import LocalComponentToolBinding
from literate_ai.adapters.retained_project_inputs import (
    discover_retained_project_inputs,
)
from literate_ai.contracts import ContentIdentity
from literate_ai.contracts.retained_project import RetainedProjectLimits
from literate_ai.contracts.sbom import retained_project_bom_ref
from tests.critical import test_retained_project_execution as execution_fixtures
from tests.support.fixtures_retained_project_sbom import retained_project_sbom_fixture


class RetainedProjectDependencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "sdk").mkdir()
        tool = self.root / "sdk/tool.exe"
        # The observer is explicitly simulated in this contract fixture.
        # Native inspection is exercised by the real compiled command group.
        # Windows derives executable mode from the filename, not chmod(0755).
        tool.write_bytes(b"captured tool")
        tool.chmod(0o755)
        self.manifest = discover_retained_project_inputs(
            self.root,
            {"sdk": "sdk"},
            RetainedProjectLimits(10, 4096, 8192),
            executable_paths=("sdk/tool.exe",),
        )
        plan, _locks = retained_project_sbom_fixture()
        identity = ContentIdentity.parse_uri(
            "sha256:" + self.manifest.members[0].sha256
        )
        self.plan = replace(
            plan,
            manifest_identity=self.manifest.identity,
            profile=replace(plan.profile, tools=(("tool", "sdk/tool.exe", identity),)),
        )
        self.binding = LocalComponentToolBinding(str(tool), authority_identity=identity)
        self.environment = {
            "PATH": str(tool.parent),
            "HOME": str(self.root),
            "LC_ALL": "C",
        }
        self.root_ref = retained_project_bom_ref(self.plan.identity)
        self.raw = HostDependencyObservation(
            (
                {
                    "bom-ref": "urn:fixture:library",
                    "type": "file",
                    "name": "library",
                    "version": "1",
                },
            ),
            ((self.root_ref, "urn:fixture:library"),),
        )
        self.factory = self.enterContext(
            patch.object(dependencies, "PortableHostDependencyObserver")
        )
        self.factory.return_value.observe.return_value = self.raw

    def guard(self, **changes):
        values = dict(
            inputs=self.root,
            manifest=self.manifest,
            plan=self.plan,
            tools=(self.binding,),
            environment=self.environment,
        )
        return dependencies.RetainedProjectDependencyGuard(**{**values, **changes})

    def test_exported_dict_mutation_cannot_change_frozen_custody(self):
        guard = self.guard()
        identity = guard.identity
        guard.observation.components[0]["version"] = "forged"
        self.environment["HOME"] = "changed caller mapping"
        self.assertEqual(guard.identity, identity)
        self.assertEqual(guard.observation.components[0]["version"], "1")
        guard.require_unchanged()

    def test_mutating_the_observer_result_refuses_instead_of_mutating_baseline(self):
        guard = self.guard()
        self.raw.components[0]["version"] = "2"
        with self.assertRaisesRegex(ValueError, "observation-changed"):
            guard.require_unchanged()

    def test_observer_uses_explicit_environment_without_ambient_loader_injection(self):
        with patch.dict(
            os.environ,
            {"LD_LIBRARY_PATH": "/tmp/ambient", "DYLD_LIBRARY_PATH": "/tmp/ambient"},
        ):
            self.guard()
        values = self.factory.call_args.kwargs
        self.assertEqual(values["windows_environment"], self.environment)
        self.assertEqual(values["toolchain_commands"], (self.binding.command,))
        for name in (
            "linux_loader_paths",
            "freebsd_loader_paths",
            "macos_loader_paths",
        ):
            self.assertEqual(values[name].to_environment(), {})

    def test_darwin_inspector_uses_retained_selection_and_still_refuses_scripts(self):
        xcrun = self.root / "xcrun"
        dyld_info = self.root / "dyld_info"
        native = self.root / "build-native"
        binaries = {str(xcrun): 1, str(dyld_info): 2, str(native): 3}
        for path, number in binaries.items():
            binary = Path(path)
            binary.write_bytes(bytes.fromhex("cffaedfe") + bytes([number]))
            binary.chmod(0o755)
        shell = self.root / "build-shell"
        shell.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        shell.chmod(0o755)
        build = {"artifact_path": str(self.root)}
        lookup = [str(xcrun), "--no-cache", "--find", "dyld_info"]

        def run_inspector(command, **_options):
            if command == lookup:
                output = os.fsencode(dyld_info)
            else:
                number = binaries[command[-1]]
                output = (
                    f"image [arm64]:\n-uuid:\n"
                    f"{number:08X}-1234-1234-1234-123456789ABC\n"
                ).encode()
            return CompletedProcess(command, 0, output, b"")

        for developer_dir in ("", "/Applications/Reviewed.app/Contents/Developer"):
            with self.subTest(developer_dir=developer_dir):
                environment = {"PATH": str(self.root)}
                expected = {"PATH": os.defpath, "LC_ALL": "C"}
                if developer_dir:
                    environment["DEVELOPER_DIR"] = developer_dir
                    expected["DEVELOPER_DIR"] = developer_dir
                with (
                    patch.object(
                        dependencies,
                        "PortableHostDependencyObserver",
                        PortableHostDependencyObserver,
                    ),
                    patch(
                        "literate_ai.adapters.dependencies.observation.sys.platform",
                        "darwin",
                    ),
                    patch.dict(
                        os.environ,
                        {
                            "DEVELOPER_DIR": "/Caller.app/Contents/Developer",
                            "DYLD_INSERT_LIBRARIES": "/caller/loader.dylib",
                            "PATH": str(self.root / "caller-bin"),
                        },
                    ),
                    patch(
                        "literate_ai.adapters.dependencies.observation_common.shutil.which",
                        side_effect=lambda name, **_options: (
                            str(xcrun) if name == "xcrun" else name
                        ),
                    ) as which,
                    patch(
                        "literate_ai.adapters.dependencies.observation_macos.subprocess.run",
                        side_effect=run_inspector,
                    ) as run,
                    patch(
                        "literate_ai.adapters.dependencies.observation_macos._macos_boot_session",
                        return_value=None,
                    ),
                ):
                    observer = dependencies._observer(
                        ((str(native),),), environment, artifact_files=()
                    )
                    observation = observer.observe(build, root_ref=self.root_ref)
                    which.assert_any_call("xcrun", path=os.defpath)
                    self.assertEqual(run.call_args_list[0].args[0], lookup)
                    self.assertTrue(
                        any(
                            call.args[0][0] == str(dyld_info)
                            and call.args[0][-1] == str(native)
                            for call in run.call_args_list[1:]
                        )
                    )
                    for call in run.call_args_list:
                        self.assertEqual(call.kwargs["env"], expected)

                    # Matching observations may reuse facts, but lookup is always fresh.
                    run.reset_mock()
                    self.assertEqual(
                        observer.observe(build, root_ref=self.root_ref), observation
                    )
                    self.assertEqual(run.call_args.args[0], lookup)
                    run.assert_called_once()

                    run.reset_mock()
                    observer = dependencies._observer(
                        ((str(shell),),), environment, artifact_files=()
                    )
                    with self.assertRaises(DependencyObservationError) as raised:
                        observer.observe(build, root_ref=self.root_ref)
                    self.assertEqual(
                        raised.exception.code, "dependencies.macos-toolchain-not-macho"
                    )
                    run.assert_called_once()
                    self.assertEqual(run.call_args.args[0], lookup)

    @unittest.skipUnless(
        sys.platform == "darwin" and shutil.which("xcrun", path=os.defpath),
        "requires native macOS xcrun/Xcode installation",
    )
    def test_native_darwin_xcode_selection_ignores_conflicting_caller_developer_dir(
        self,
    ):
        xcrun = shutil.which("xcrun", path=os.defpath)
        self.assertIsNotNone(xcrun)
        native = Path("/usr/bin/true")
        self.assertTrue(native.is_file())
        shell = self.root / "build-shell"
        shell.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        shell.chmod(0o755)
        build = {"artifact_path": str(self.root)}

        def probe_dyld_info(developer_dir: str | None) -> str | None:
            env = {"PATH": os.defpath, "LC_ALL": "C"}
            if developer_dir:
                env["DEVELOPER_DIR"] = developer_dir
            completed = subprocess.run(
                [xcrun, "--no-cache", "--find", "dyld_info"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if completed.returncode != 0:
                return None
            resolved = Path(completed.stdout.strip())
            if not resolved.is_file():
                return None
            return str(resolved.resolve())

        def observed_macho_paths(observation: HostDependencyObservation) -> set[str]:
            paths: set[str] = set()
            for component in observation.components:
                for prop in component.get("properties", ()):
                    if prop.get("name") == "literate-ai:macho-resolved-path":
                        paths.add(str(prop.get("value", "")))
            return paths

        default_dyld = probe_dyld_info(None)
        if default_dyld is None:
            self.skipTest("system default Xcode/CLT dyld_info unavailable")

        installed_selections: dict[str, str] = {}
        for candidate in (
            "/Applications/Xcode.app/Contents/Developer",
            "/Library/Developer/CommandLineTools",
        ):
            if Path(candidate).is_dir():
                found = probe_dyld_info(candidate)
                if found is not None:
                    installed_selections[candidate] = found

        bogus_dir = str(self.root / "Nonexistent.app/Contents/Developer")
        alt_real_dir = next(
            (
                dev_dir
                for dev_dir, dyld_path in installed_selections.items()
                if dyld_path != default_dyld
            ),
            None,
        )

        with patch.object(
            dependencies,
            "PortableHostDependencyObserver",
            PortableHostDependencyObserver,
        ):
            # 1. Default retained selection ignores conflicting caller DEVELOPER_DIR
            #    (both bogus and an alternate real installation if present).
            conflicting_callers = [bogus_dir]
            if alt_real_dir is not None:
                conflicting_callers.append(alt_real_dir)
            for caller_dir in conflicting_callers:
                with (
                    self.subTest(mode="default", caller_dir=caller_dir),
                    patch.dict(
                        os.environ,
                        {
                            "DEVELOPER_DIR": caller_dir,
                            "DYLD_INSERT_LIBRARIES": str(self.root / "caller.dylib"),
                            "PATH": str(self.root / "caller-bin"),
                        },
                    ),
                ):
                    observer = dependencies._observer(
                        ((str(native),),), {"PATH": os.defpath}, artifact_files=()
                    )
                    obs = observer.observe(build, root_ref=self.root_ref)
                    paths = observed_macho_paths(obs)
                    self.assertIn(default_dyld, paths)
                    self.assertIn(str(native.resolve()), paths)
                    if caller_dir in installed_selections:
                        self.assertNotIn(installed_selections[caller_dir], paths)

            # 2. Explicit retained DEVELOPER_DIR uses the selected Xcode/CLT even
            #    when caller DEVELOPER_DIR points elsewhere.
            observations_by_dyld: dict[str, HostDependencyObservation] = {}
            for selected_dir, expected_dyld in installed_selections.items():
                conflicting = next(
                    (
                        other_dir
                        for other_dir, other_dyld in installed_selections.items()
                        if other_dyld != expected_dyld
                    ),
                    bogus_dir,
                )
                with (
                    self.subTest(
                        mode="explicit",
                        selected_dir=selected_dir,
                        caller_dir=conflicting,
                    ),
                    patch.dict(
                        os.environ,
                        {
                            "DEVELOPER_DIR": conflicting,
                            "DYLD_INSERT_LIBRARIES": str(self.root / "caller.dylib"),
                            "PATH": str(self.root / "caller-bin"),
                        },
                    ),
                ):
                    observer = dependencies._observer(
                        ((str(native),),),
                        {"PATH": os.defpath, "DEVELOPER_DIR": selected_dir},
                        artifact_files=(),
                    )
                    obs = observer.observe(build, root_ref=self.root_ref)
                    paths = observed_macho_paths(obs)
                    self.assertIn(expected_dyld, paths)
                    self.assertIn(str(native.resolve()), paths)
                    if conflicting in installed_selections:
                        self.assertNotIn(installed_selections[conflicting], paths)
                    observations_by_dyld[expected_dyld] = obs

            if len(observations_by_dyld) >= 2:
                distinct = list(observations_by_dyld.values())
                self.assertNotEqual(distinct[0], distinct[1])

            # 3. Invalid retained DEVELOPER_DIR fails closed even when caller
            #    DEVELOPER_DIR points to a valid Xcode installation.
            valid_caller = next(iter(installed_selections), "")
            with (
                self.subTest(mode="invalid-retained-selection"),
                patch.dict(
                    os.environ,
                    {"DEVELOPER_DIR": valid_caller} if valid_caller else {},
                ),
            ):
                observer = dependencies._observer(
                    ((str(native),),),
                    {"PATH": os.defpath, "DEVELOPER_DIR": bogus_dir},
                    artifact_files=(),
                )
                with self.assertRaises(DependencyObservationError):
                    observer.observe(build, root_ref=self.root_ref)

            # 4. Native inspector still refuses shell scripts.
            with (
                self.subTest(mode="refuse-script"),
                patch.dict(os.environ, {"DEVELOPER_DIR": bogus_dir}),
            ):
                observer = dependencies._observer(
                    ((str(shell),),), {"PATH": os.defpath}, artifact_files=()
                )
                with self.assertRaises(DependencyObservationError) as raised:
                    observer.observe(build, root_ref=self.root_ref)
                self.assertEqual(
                    raised.exception.code, "dependencies.macos-toolchain-not-macho"
                )

    def test_changed_command_environment_or_tool_set_refuses_before_observing(self):
        guard = self.guard()
        self.factory.reset_mock()
        for changes in (
            {"environment": {**self.environment, "PATH": "/foreign"}},
            {"tools": ()},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, "command-context-changed"),
            ):
                guard.require_unchanged(**changes)
        self.factory.assert_not_called()

    def test_missing_substituted_or_extended_tool_bindings_refuse(self):
        changed = LocalComponentToolBinding(
            self.binding.executable,
            ("unreviewed-argument",),
            authority_identity=self.binding.authority_identity,
        )
        for tools in ((), (changed,), (self.binding, self.binding)):
            with (
                self.subTest(tools=tools),
                self.assertRaisesRegex(ValueError, "mismatch"),
            ):
                self.guard(tools=tools)
        self.factory.assert_not_called()

    def test_empty_duplicate_dangling_or_disconnected_graphs_refuse(self):
        ref = "urn:fixture:library"
        for value in (
            object(),
            HostDependencyObservation((), ()),
            HostDependencyObservation(self.raw.components * 2, self.raw.edges),
            HostDependencyObservation(self.raw.components, self.raw.edges * 2),
            HostDependencyObservation(
                self.raw.components, ((self.root_ref, "missing"),)
            ),
            HostDependencyObservation(self.raw.components, ()),
            HostDependencyObservation(
                ({"bom-ref": self.root_ref},), ((self.root_ref, ref),)
            ),
        ):
            self.factory.return_value.observe.return_value = value
            with (
                self.subTest(value=value),
                self.assertRaises(dependencies.RetainedProjectDependencyError),
            ):
                self.guard()

    def test_observer_failure_and_observation_budget_refuse(self):
        self.factory.return_value.observe.side_effect = DependencyObservationError(
            "fixture.unavailable", "cannot inspect"
        )
        with self.assertRaisesRegex(ValueError, "observation-rejected"):
            self.guard()
        self.factory.return_value.observe.side_effect = None
        with patch.object(dependencies, "_MAX_OBSERVATION_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "observation-budget"):
                self.guard()


@unittest.skipUnless(
    os.name != "nt" and shutil.which("cc"), "requires native POSIX fixture"
)
class RetainedDependencyLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        execution_fixtures.RetainedProjectExecutionTests.setUpClass()
        cls.addClassCleanup(
            execution_fixtures.RetainedProjectExecutionTests.doClassCleanups
        )

    def test_only_verified_manifest_selection_can_observe_a_tree_with_source_links(
        self,
    ):
        fixture = execution_fixtures.RetainedProjectExecutionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        (fixture.source / "src/alias").symlink_to("main.txt")
        fixture.manifest = discover_retained_project_inputs(
            fixture.source,
            {"src": "source", "tools": "toolchain", "test-policy.json": "test-policy"},
            fixture.manifest.limits,
            allow_internal_symlinks=True,
            executable_paths=(fixture.runner_path,),
        )
        fixture.plan = replace(
            fixture.plan, manifest_identity=fixture.manifest.identity
        )
        fixture.current = fixture.plan
        tool = (str(fixture.source / "tools/runner"),)
        with self.assertRaisesRegex(DependencyObservationError, "symlinks"):
            PortableHostDependencyObserver(toolchain_commands=(tool,)).observe(
                {"artifact_path": str(fixture.source)}, root_ref="urn:fixture:default"
            )
        empty = PortableHostDependencyObserver(
            toolchain_commands=(tool,), artifact_files=()
        ).observe(
            {"artifact_path": str(fixture.source)},
            root_ref="urn:fixture:explicit-empty",
        )
        self.assertTrue(empty.components)
        workspace = fixture.workspace()
        for _ in fixture.plan.profile.actions:
            workspace.execute_next()
        self.assertTrue((workspace.inputs / "src/alias").is_symlink())
        self.assertTrue(workspace.dependency_observation.components)
