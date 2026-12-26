"""End-to-end public CLI qualification for #22 (RETAINED-PROJECT-001 / ADR 0048).

Exercises a provider-neutral mixed-source + binary-asset + dependency fixture
at unqualified conversion stage ``wrapped`` through the public CLI:
- read-only ``rebuild`` and ``package retained-project`` planning without mutation
- authorized build, complete tests, docs, independent acceptance, and deterministic ZIP
- repeat/determinism (byte-identical payload/manifests across runs)
- relocation (moving the project root preserves plan identity and payload)
- stale source, binary asset, dependency, extra file, and profile-mutation refusal
- failed-test, wrong-target/auth refusal, and preserved ``wrapped`` authority
- unchanged refusal of ordinary ``rebuild`` and ``--retained-source`` at ``wrapped``
- unchanged refusal of unauthorized conversion-stage / release-authority transfer.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import literate_ai
from literate_ai.adapters.builders._process import run_bounded_process
from literate_ai.adapters.component_lock_application import (
    current_project_component_locks,
)
from literate_ai.adapters.conversion_authority import (
    FilesystemConversionAuthorityStore,
)
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
    host_platform_selector,
)
from literate_ai.adapters.retained_project_inputs import (
    discover_retained_project_inputs,
)
from literate_ai.adapters.retained_receipt_promotion import (
    retained_project_runner_identity,
)
from literate_ai.adapters.standard_lifecycle_binding import (
    InstalledFrameworkDistribution,
    InstalledFrameworkDistributionMember,
    resolve_standard_project_lifecycle_driver,
)
from literate_ai.cli import main
from literate_ai.contracts import (
    BlobRef,
    ContentIdentity,
    ProjectInitializationOrigin,
    ProjectTestReceiptPolicy,
    RepositoryParentSelection,
    StandardProjectLifecycleDriver,
    canonical_identity,
    canonical_json_bytes,
    load_current_standard_lifecycle_policy,
)
from literate_ai.contracts.executable_components.packages import PackageResult
from literate_ai.contracts.execution_dispatch import (
    ExecutionWorker,
    ExecutionWorkerKind,
)
from literate_ai.contracts.flavors import FlavorAxis
from literate_ai.contracts.operator_adoption import ConversionAuthorityStage
from literate_ai.contracts.retained_darwin_toolchain import (
    RetainedDarwinFile,
    RetainedDarwinTool,
    RetainedDarwinToolchain,
)
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectManifest,
)
from literate_ai.contracts.retained_project_acceptance import (
    RetainedProjectAcceptanceCase,
    RetainedProjectAcceptancePolicy,
)
from literate_ai.contracts.retained_project_lifecycle import (
    RetainedProjectAction,
    RetainedProjectProfile,
)
from literate_ai.contracts.retained_project_package import RetainedProjectPackageResult
from literate_ai.contracts.retained_project_receipt import RetainedProjectReceipt
from literate_ai.contracts.retained_project_tests import (
    RetainedProjectExpectedCase,
    RetainedProjectTestPolicy,
)
from literate_ai.projects import load_project
from literate_ai.storage.cas import FileSystemCAS
from literate_ai.version import DISTRIBUTION_VERSION

KINDS = (
    "acceptance-result",
    "build-result",
    "resolved-sbom",
    "source-sbom",
    "test-report",
    "test-runner",
    "workspace-admission",
)

BINARY_ASSET_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe\x00\x01"
    b"retained-binary-asset\x00\x80\x81\x82\xff"
)
DEPENDENCY_LOCK_BYTES = b"dep:widget=1.2.3\nsha256:0123456789abcdef\n"

MIXED_RUNNER_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static int copy_file(const char *src, const char *dst, int mode) {
    FILE *in = fopen(src, "rb");
    FILE *out = fopen(dst, "wb");
    if (!in || !out) {
        if (in) fclose(in);
        if (out) fclose(out);
        return 4;
    }
    int c;
    while ((c = fgetc(in)) != EOF) {
        if (fputc(c, out) == EOF) {
            fclose(in);
            fclose(out);
            return 5;
        }
    }
    if (ferror(in) || fclose(in) || fclose(out)) return 6;
    return chmod(dst, mode) ? 7 : 0;
}

static int files_equal(const char *a, const char *b) {
    FILE *x = fopen(a, "rb");
    FILE *y = fopen(b, "rb");
    if (!x || !y) {
        if (x) fclose(x);
        if (y) fclose(y);
        return 0;
    }
    int c, d;
    do {
        c = fgetc(x);
        d = fgetc(y);
        if (c != d) {
            fclose(x);
            fclose(y);
            return 0;
        }
    } while (c != EOF);
    int ok = !ferror(x) && !ferror(y);
    fclose(x);
    fclose(y);
    return ok;
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "echo")) {
        int c;
        while ((c = getchar()) != EOF) {
            if (putchar(c) == EOF) return 9;
        }
        return ferror(stdin) ? 10 : 0;
    }
    if (argc == 5 && !strcmp(argv[1], "export")) {
        if (copy_file(argv[0], argv[2], 0755)) return 11;
        if (copy_file(argv[3], argv[4], 0644)) return 12;
        return 0;
    }
    if (argc == 6 && !strcmp(argv[1], "test")) {
        int bin_ok = files_equal(argv[0], argv[2]);
        int asset_ok = files_equal(argv[3], argv[4]);
        FILE *f = fopen(argv[5], "wb");
        if (!f) return 13;
        if (bin_ok && asset_ok) {
            fputs(
                "{\"schema\":\"literate-ai/retained-project-test-report@1\","
                "\"action\":\"tests\",\"cases\":[{\"id\":\"mixed-asset-suite\","
                "\"outcome\":\"passed\",\"reason\":null}]}",
                f
            );
            return fclose(f) ? 14 : 0;
        }
        fputs(
            "{\"schema\":\"literate-ai/retained-project-test-report@1\","
            "\"action\":\"tests\",\"cases\":[{\"id\":\"mixed-asset-suite\","
            "\"outcome\":\"failed\",\"reason\":\"byte mismatch\"}]}",
            f
        );
        fclose(f);
        return 15;
    }
    if (argc == 3 && !strcmp(argv[1], "docs")) {
        FILE *f = fopen(argv[2], "wb");
        if (!f) return 16;
        fputs("Mixed source, binary asset, and dependency retained suite.\n", f);
        return fclose(f) ? 17 : 0;
    }
    if (argc == 2 && !strcmp(argv[1], "empty")) return 0;
    return 18;
}
"""


def _id(raw: bytes) -> ContentIdentity:
    return ContentIdentity.parse_uri("sha256:" + hashlib.sha256(raw).hexdigest())


def _tree_snapshot(root: Path) -> dict[str, tuple[int, str]]:
    result: dict[str, tuple[int, str]] = {}
    for current, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = Path(current) / name
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            result[rel] = (
                path.stat().st_mode & 0o777,
                hashlib.sha256(data).hexdigest(),
            )
    return result


def _binding_observations():
    library = Path(literate_ai.__file__).resolve()
    repository = Path(__file__).resolve().parents[2]
    if not library.is_relative_to(repository / "src"):
        return {}, nullcontext()
    content = library.read_bytes()
    distribution = InstalledFrameworkDistribution(
        "literate-ai",
        DISTRIBUTION_VERSION,
        (
            InstalledFrameworkDistributionMember(
                "literate_ai/__init__.py",
                len(content),
                "sha256:" + hashlib.sha256(content).hexdigest(),
            ),
        ),
    )
    policy = load_current_standard_lifecycle_policy()
    driver = StandardProjectLifecycleDriver(distribution.identity, policy.identity)
    receipt = ProjectTestReceiptPolicy(
        policy.policy_id,
        policy.policy_version,
        driver.identity,
        policy.required_evidence_kinds,
        policy.minimum_test_count,
    )
    return (
        {
            "standard_binding_provider": lambda: (driver, receipt),
            "initialization_origin_provider": lambda: ProjectInitializationOrigin(
                "https://github.com/jordanhubbard/literate-ai.git",
                "a" * 40,
                "literate-ai",
                "1.4.0",
            ),
        },
        patch(
            "literate_ai.cli.rebuild.resolve_standard_project_lifecycle_driver",
            lambda value: resolve_standard_project_lifecycle_driver(
                value, distribution_observer=lambda: distribution
            ),
        ),
    )


def _author_wrapped_mixed_project(
    root: Path,
    invoke,
    init_observations: dict[str, object],
    *,
    fail_test: bool = False,
    darwin_toolchain: RetainedDarwinToolchain | None = None,
) -> tuple[Path, str]:
    project = root / "wrapped-mixed"
    FilesystemProjectInitializationAdapter(**init_observations).initialize(
        project,
        flavor_selectors=("+python", host_platform_selector(), "+package-zip"),
        parent_selection=RepositoryParentSelection.root(),
        bootstrap_tools=False,
        default_branch="main",
    )
    for component_root in load_project(project).definition.component_roots:
        for component in sorted((project / component_root).rglob("component.md")):
            status, env = invoke(["lock", str(component.parent)])
            if status != 0:
                raise AssertionError(env)
    locks = current_project_component_locks(load_project(project))
    zip_locks = []
    for lock in locks:
        node = next(n for n in lock.nodes if n.revision.identity == lock.root_revision)
        if any(
            v.value == "zip"
            for slot in node.target_flavor_selection.slots
            if slot.slot.axis is FlavorAxis.PACKAGING
            for v in slot.selected
        ):
            zip_locks.append(lock)
    assert len(zip_locks) == 1
    provider_lock_uri = zip_locks[0].identity.uri

    for folder in (
        "original",
        "assets",
        "deps",
        "tools",
        "build",
        "tests",
        "verification",
        "retained-docs",
    ):
        (project / folder).mkdir(exist_ok=True)

    source = project / "original/runner.c"
    source.write_text(MIXED_RUNNER_C, encoding="utf-8")
    asset = project / "assets/logo.bin"
    asset.write_bytes(BINARY_ASSET_BYTES)
    wrong_asset = project / "assets/wrong.bin"
    wrong_asset.write_bytes(BINARY_ASSET_BYTES + b"\x00")
    dep = project / "deps/dep-lock.txt"
    dep.write_bytes(DEPENDENCY_LOCK_BYTES)
    (project / "retained-docs/commands.md").write_text(
        "# Docs\nWrites deterministic docs.txt.\n", encoding="utf-8"
    )
    (project / "tests/suite.md").write_text(
        "# Suite\nCompares exported binary and binary asset.\n", encoding="utf-8"
    )

    if darwin_toolchain is None:
        tool = project / "tools/runner"
        compiler = shutil.which("cc")
        assert compiler is not None
        compiled = run_bounded_process(
            [compiler, "-O0", str(source), "-o", str(tool)],
            cwd=project,
            environment=dict(os.environ),
            timeout_seconds=60,
            stdout_limit_bytes=65536,
            stderr_limit_bytes=65536,
            terminate_descendants=True,
            trace=False,
            error_prefix="mixed.fixture.compile",
        )
        if compiled.returncode != 0:
            raise AssertionError((compiled.returncode, compiled.stderr))
        tool.chmod(0o755)
    else:
        source.write_text(
            '#include "generated.h"\n'
            "#if BOOTSTRAP_RESULT != 770\n#error bootstrap required\n#endif\n"
            + MIXED_RUNNER_C,
            encoding="utf-8",
        )

    policy = ProjectTestReceiptPolicy(
        "mixed-asset-suite",
        "1.0.0",
        canonical_identity("unbound runner intent"),
        KINDS,
        1,
    )
    tests = RetainedProjectTestPolicy(
        policy.identity,
        (RetainedProjectExpectedCase("mixed-asset-suite", "tests"),),
        (("tests", "test-result.json"),),
    )
    test_path = project / "test-policy.json"
    test_path.write_bytes(canonical_json_bytes(tests.to_dict()))

    acceptance = RetainedProjectAcceptancePolicy(
        tuple(lock.identity for lock in locks),
        (
            RetainedProjectAcceptanceCase(
                "exact-binary-stream",
                "accept",
                "app.bin",
                ("echo",),
                b"\x00binary\xffpayload\n",
                0,
                b"\x00binary\xffpayload\n",
                b"",
                10,
            ),
        ),
    )
    acceptance_raw = canonical_json_bytes(acceptance.to_dict())
    (project / "verification/retained-project-acceptance.json").write_bytes(
        acceptance_raw
    )

    test_asset_arg = (
        "{input_root}/assets/wrong.bin" if fail_test else "{input_root}/assets/logo.bin"
    )
    actions = (
        RetainedProjectAction(
            "build",
            "build",
            "runner",
            (
                "export",
                "{output_root}/app.bin",
                "{input_root}/assets/logo.bin",
                "{output_root}/logo.bin",
            ),
            (),
            ("native-product", "binary-asset"),
            ("app.bin", "logo.bin"),
            20,
        ),
        RetainedProjectAction(
            "tests",
            "test",
            "runner",
            (
                "test",
                "{output_root}/app.bin",
                test_asset_arg,
                "{output_root}/logo.bin",
                "{output_root}/test-result.json",
            ),
            ("build",),
            ("mixed-asset-suite",),
            ("test-result.json",),
            20,
        ),
        RetainedProjectAction(
            "docs",
            "docs",
            "runner",
            ("docs", "{output_root}/docs.txt"),
            ("build",),
            ("original-docs",),
            ("docs.txt",),
            20,
        ),
        RetainedProjectAction(
            "accept",
            "accept",
            "runner",
            ("empty",),
            ("tests", "docs"),
            ("exact-binary-stream",),
            (),
            20,
        ),
    )

    if darwin_toolchain is None:
        executables = ("tools/runner",)
        tools = (("runner", "tools/runner", _id(tool.read_bytes())),)
    else:
        selected = {tool.name: tool.file.path for tool in darwin_toolchain.tools}
        (project / "build/Makefile").write_text(
            "bootstrap:\n"
            '\t"$(CC)" -isysroot "$(SDKROOT)" -include TargetConditionals.h '
            '"$(SRC)/bootstrap.c" -o bootstrap\n'
            "compile:\n"
            "\t./bootstrap > generated.h\n"
            '\t"$(CC)" -isysroot "$(SDKROOT)" -I. "$(SRC)/runner.c" -o "$(APP)"\n'
            "denied: compile\n"
            "\t/usr/bin/true\n"
            "early: bootstrap\n"
            "\t./bootstrap > generated.h\n"
            "replace-bootstrap:\n"
            '\t/bin/cp "$(CC)" bootstrap\n'
            "foreign-sdk:\n"
            '\t"$(CC)" -isysroot "$(SRC)/different.sdk" '
            '-include TargetConditionals.h "$(SRC)/bootstrap.c" -o bootstrap\n',
            encoding="utf-8",
        )
        alternate_include = project / "original/different.sdk/usr/include"
        alternate_include.mkdir(parents=True)
        (alternate_include / "TargetConditionals.h").write_text(
            "#error unexpected SDK header was readable\n", encoding="utf-8"
        )
        (project / "original/bootstrap.c").write_text(
            "#include <stdio.h>\n"
            "#if !TARGET_OS_OSX\n#error macOS SDK required\n#endif\n"
            'int main(void) { return puts("#define BOOTSTRAP_RESULT 770") < 0; }\n',
            encoding="utf-8",
        )
        build = project / "tools/build-native"
        build.write_text(
            "#!/bin/bash\nset -eu\n"
            'if [ "$1" = build ]; then\n'
            '  shift\n  [ "$DEVELOPER_DIR" = "$1" ]\n'
            '  "${10}" retained-toolchain\n'
            '  "$2" -f "$3" "$4" SHELL=/bin/bash "CC=$5" "SRC=$6" "APP=$7"\n'
            '  if [ "$4" != bootstrap ]; then /bin/cp "$8" "$9"; fi\n'
            'else\n  shift\n  exec "$@"\nfi\n',
            encoding="utf-8",
        )
        build.chmod(0o755)
        executables = ("tools/build-native",)
        tools = (("build-native", "tools/build-native", _id(build.read_bytes())),)
        app = "{output_root}/app.bin"
        build = replace(
            actions[0],
            tool="build-native",
            argv=(
                "build",
                darwin_toolchain.developer_dir,
                selected["make"],
                "{input_root}/build/Makefile",
                "compile",
                selected["clang"],
                "{input_root}/original",
                app,
                "{input_root}/assets/logo.bin",
                "{output_root}/logo.bin",
                selected["required-tool"],
            ),
            timeout_seconds=120,
        )
        actions = (
            replace(
                build,
                action_id="bootstrap",
                argv=(*build.argv[:4], "bootstrap", *build.argv[5:]),
                inventory=("native-bootstrap",),
                outputs=(),
            ),
            replace(build, requires=("bootstrap",)),
            *(
                replace(action, tool="build-native", argv=("run", app, *action.argv))
                for action in actions[1:]
            ),
        )

    loaded = load_project(project)
    framework_root = loaded.framework_root
    prefix = (
        ""
        if framework_root == project
        else f"{framework_root.relative_to(project).as_posix()}/"
    )
    release_policy_rel = f"{prefix}literate.release.json"
    roots = {
        "original": "source",
        "assets": "asset",
        "deps": "dependency",
        "tools": "toolchain",
        "build": "build-definition",
        "tests": "test-definition",
        "retained-docs": "docs-definition",
        "test-policy.json": "test-policy",
        release_policy_rel: "release-policy",
        **{path: "specification" for path in loaded.definition.component_roots},
    }
    limits = RetainedProjectLimits(100, 8 * 1024**2, 16 * 1024**2)
    profile_path = project / "build/profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    manifest = discover_retained_project_inputs(
        project, roots, limits, executable_paths=executables
    )
    profile = RetainedProjectProfile(
        "host",
        ExecutionWorker("local", ExecutionWorkerKind.LOCAL).identity,
        manifest.role_identity({"sdk", "toolchain"}),
        manifest.role_identity({"dependency"}),
        _id(test_path.read_bytes()),
        _id((framework_root / "literate.release.json").read_bytes()),
        tools,
        actions,
        ("app.bin", "logo.bin", "docs.txt"),
        _id(acceptance_raw),
        darwin_toolchain=darwin_toolchain,
    )
    runner = retained_project_runner_identity(
        SimpleNamespace(profile=profile), manifest, tests
    )
    policy = replace(policy, runner_identity=runner)
    tests = replace(tests, project_policy_identity=policy.identity)
    test_path.write_bytes(canonical_json_bytes(tests.to_dict()))
    profile = replace(profile, test_policy_identity=_id(test_path.read_bytes()))
    profile_path.write_bytes(canonical_json_bytes(profile.to_dict()))
    manifest = discover_retained_project_inputs(
        project, roots, limits, executable_paths=executables
    )
    (project / "manifest.json").write_bytes(canonical_json_bytes(manifest.to_dict()))

    manifest_path = framework_root / "literate.project.json"
    configuration = json.loads(manifest_path.read_bytes())
    configuration["test_receipt_policy"] = policy.to_dict()
    manifest_path.write_bytes(canonical_json_bytes(configuration))

    status, env = invoke(["project", "documentation-review", str(project), "--record"])
    if status != 0:
        raise AssertionError(env)

    # Establish unqualified conversion stage WRAPPED (not ORIGINAL, not QUALIFIED).
    loaded = load_project(project)
    FilesystemConversionAuthorityStore(project).initialize(
        project_id=loaded.definition.project_id,
        evidence_identity=canonical_identity({"wrapped-baseline": True}),
    )
    return project, provider_lock_uri


@unittest.skipUnless(os.name != "nt" and shutil.which("cc"), "native POSIX C required")
class RetainedProjectMixedAssetLifecycleTests(unittest.TestCase):
    """Prove #22 / ADR 0048 on a wrapped mixed-source + binary-asset fixture."""

    def _run_with_env(self, root: Path):
        init_obs, binding_ctx = _binding_observations()
        env_ctx = patch.dict(
            os.environ,
            {
                "LITAI_CONFIG_DIR": str(root / "operator"),
                "LITAI_STATE_DIR": str(root / "state"),
            },
        )
        return init_obs, binding_ctx, env_ctx

    def _invoke(self, arguments: list[str]) -> tuple[int, dict[str, object]]:
        output, errors = io.StringIO(), io.StringIO()
        status = main(["--json", *arguments], stdout=output, stderr=errors)
        return status, json.loads(output.getvalue() or errors.getvalue())

    @unittest.skipUnless(sys.platform == "darwin", "installed macOS Xcode required")
    def test_installed_darwin_make_toolchain_receipt_and_refusals(self):
        with tempfile.TemporaryDirectory(prefix="retained-darwin-770-") as temporary:
            root = Path(temporary).resolve()
            init_obs, binding_ctx, env_ctx = self._run_with_env(root)
            developer_dir = Path(
                subprocess.check_output(
                    ("/usr/bin/xcode-select", "--print-path"),
                    env={"PATH": os.defpath},
                    text=True,
                    timeout=30,
                ).strip()
            ).resolve(strict=True)
            if not (developer_dir / "Toolchains/XcodeDefault.xctoolchain").is_dir():
                if os.environ.get("LITAI_REQUIRE_DARWIN_TOOLCHAIN_FIXTURE") == "1":
                    self.fail("qualification requires an installed full Xcode")
                self.skipTest("fixture requires an installed full Xcode")

            def xcrun(*args):
                return subprocess.check_output(
                    ("/usr/bin/xcrun", "--no-cache", "--sdk", "macosx", *args),
                    env={"PATH": os.defpath, "DEVELOPER_DIR": str(developer_dir)},
                    text=True,
                    timeout=30,
                ).strip()

            def pinned(path, *, root=None):
                return RetainedDarwinFile(
                    str(path.relative_to(root) if root is not None else path),
                    _id(path.read_bytes()),
                )

            sdk = Path(xcrun("--show-sdk-path")).resolve(strict=True)
            helper = root / "required-tool"
            helper.write_bytes(Path("/bin/echo").read_bytes())
            helper.chmod(0o755)
            tools = [
                RetainedDarwinTool(
                    name,
                    pinned(Path(xcrun("--find", name)).resolve(strict=True)),
                    "xcrun",
                )
                for name in ("clang", "dyld_info", "ld", "make", "vtool")
            ]
            selected = {tool.name: tool.file.path for tool in tools}
            tools.extend(
                RetainedDarwinTool(name, pinned(path), "absolute")
                for name, path in (
                    ("sandbox-exec", Path("/usr/bin/sandbox-exec")),
                    ("cp", Path("/bin/cp")),
                    ("bash", Path("/bin/bash")),
                    ("xcrun", Path("/usr/bin/xcrun")),
                    ("required-tool", helper),
                )
            )
            selection = {
                "DEVELOPER_DIR": str(developer_dir),
                "SDKROOT": str(sdk),
                "PATH": "/usr/bin:/bin",
            }
            headers = subprocess.check_output(
                (
                    selected["clang"],
                    "-isysroot",
                    str(sdk),
                    "-x",
                    "c",
                    "-M",
                    "-MT",
                    "sdk",
                    "-",
                ),
                input="".join(
                    f"#include <{name}>\n"
                    for name in (
                        "TargetConditionals.h",
                        "stdio.h",
                        "stdlib.h",
                        "string.h",
                        "sys/stat.h",
                    )
                ),
                env=selection,
                text=True,
                timeout=30,
            )
            sdk_inputs = {
                Path(path).resolve(strict=True)
                for path in shlex.split(headers.replace("\\\n", ""))[1:]
                if Path(path).is_relative_to(sdk)
            }
            sdk_inputs.update(
                path.resolve(strict=True)
                for path in (
                    sdk / "SDKSettings.json",
                    sdk / "usr/lib/libSystem.tbd",
                    *(sdk / "usr/lib/system").glob("*.tbd"),
                )
            )
            binding = RetainedDarwinToolchain(
                ExecutionWorker("local", ExecutionWorkerKind.LOCAL).identity,
                "host",
                str(developer_dir),
                str(sdk),
                xcrun("--show-sdk-version"),
                tuple(pinned(path, root=sdk) for path in sorted(sdk_inputs)),
                ("/usr/bin", "/bin"),
                tuple(sorted(tools, key=lambda tool: tool.name)),
                (("build-native", "bash"),),
                (("bootstrap", ("bootstrap",)),),
            )
            with binding_ctx, env_ctx:
                project, provider = _author_wrapped_mixed_project(
                    root, self._invoke, init_obs, darwin_toolchain=binding
                )
                args = [
                    "package",
                    "retained-project",
                    "--project",
                    str(project),
                    "--retained-project",
                    "manifest.json",
                    "--retained-project-profile",
                    "build/profile.json",
                    "--provider-lock",
                    provider,
                    "--build-dir",
                    str(root / "generated"),
                    "--obj-dir",
                    str(root / "objects"),
                ]

                def authorized():
                    status, response = self._invoke([*args, "--retained-project-plan"])
                    self.assertEqual(status, 0, response)
                    plan = response["result"]
                    return [
                        *args,
                        "--authorize-retained-project",
                        plan.get("plan_identity") or plan["authorization_identity"],
                        "--allow-host-execution",
                    ]

                with patch.dict(
                    os.environ, {"DEVELOPER_DIR": "/conflicting/caller/Xcode"}
                ):
                    command = authorized()
                    status, response = self._invoke(command)
                    self.assertEqual(status, 0, response)

                result = response["result"]
                receipt = RetainedProjectReceipt.from_dict(result["retained_receipt"])
                self.assertFalse(receipt.to_dict()["release_authorized"])
                self.assertEqual(receipt.to_dict()["source_authority"], "original")
                store = FileSystemCAS(Path(result["custody_root"]), create=False)
                records = {ref.identity: ref for ref in receipt.records}
                completed = store.get_manifest(receipt.root("completed-run"))
                observed = store.get_manifest(
                    records[completed["command_observations"][0]]
                )
                build_observed = store.get_manifest(
                    records[completed["command_observations"][1]]
                )
                self.assertEqual(
                    [
                        member["path"]
                        for member in observed["darwin_generated_executables"]
                    ],
                    ["bootstrap"],
                )
                bootstrap = observed["darwin_generated_executables"][0]
                self.assertEqual(build_observed["darwin_bootstrap_inputs"], [bootstrap])
                self.assertTrue(store.get_bytes(records[bootstrap["identity"]]))
                self.assertEqual(
                    observed["darwin_linked_sdks"]["objects/bootstrap"],
                    build_observed["darwin_linked_sdks"]["outputs/app.bin"],
                )
                self.assertIn(
                    b"./bootstrap > generated.h",
                    store.get_bytes(records["sha256:" + build_observed["stdout"]]),
                )
                dependency = store.get_manifest(
                    records[observed["dependency_identity"]]
                )
                evidence = dependency["darwin_toolchain"]
                self.assertEqual(evidence["binding"], binding.to_dict())
                self.assertEqual(
                    evidence["environment_identity"], observed["environment_identity"]
                )
                self.assertEqual(Path(evidence["selection"]["sdk_path"]).resolve(), sdk)
                self.assertEqual(
                    Path(evidence["selection"]["tools"]["clang"]).resolve(),
                    Path(
                        next(tool.file.path for tool in tools if tool.name == "clang")
                    ),
                )

                manifest_path = project / "manifest.json"
                profile_path = project / "build/profile.json"
                profile = RetainedProjectProfile.from_dict(
                    json.loads(profile_path.read_bytes())
                )
                previous = RetainedProjectManifest.from_dict(
                    json.loads(manifest_path.read_bytes())
                )
                previous_roles = {
                    root: next(
                        member.role
                        for member in previous.members
                        if (member.path == root or member.path.startswith(root + "/"))
                    )
                    for root in previous.roots
                }

                def rewrite(current):
                    profile_path.write_bytes(canonical_json_bytes(current.to_dict()))
                    manifest = discover_retained_project_inputs(
                        project,
                        previous_roles,
                        previous.limits,
                        executable_paths=("tools/build-native",),
                    )
                    manifest_path.write_bytes(canonical_json_bytes(manifest.to_dict()))

                helper.unlink()
                status, refusal = self._invoke(command)
                self.assertNotEqual(status, 0, refusal)
                self.assertIn("retained.darwin.unavailable", json.dumps(refusal))
                helper.write_bytes(Path("/bin/echo").read_bytes())
                helper.chmod(0o755)

                rewrite(replace(profile, darwin_toolchain=None))
                status, refusal = self._invoke(authorized())
                self.assertNotEqual(status, 0, refusal)
                self.assertIn("not a direct Mach-O binary", json.dumps(refusal))

                rewrite(
                    replace(
                        profile, darwin_toolchain=replace(binding, sdk_version="0.0")
                    )
                )
                status, refusal = self._invoke(authorized())
                self.assertNotEqual(status, 0, refusal)
                self.assertIn(
                    "retained.darwin.sdk-selection-mismatch", json.dumps(refusal)
                )

                missing_developer = root / "different-Xcode"
                rewrite(
                    replace(
                        profile,
                        darwin_toolchain=replace(
                            binding,
                            developer_dir=str(missing_developer),
                            sdk_path=str(missing_developer / sdk.name),
                        ),
                    )
                )
                status, refusal = self._invoke(authorized())
                self.assertNotEqual(status, 0, refusal)
                self.assertIn("retained.darwin.unavailable", json.dumps(refusal))

                bootstrap_action, build, *rest = profile.actions

                def change_target(action, target):
                    argv = (*action.argv[:4], target, *action.argv[5:])
                    return replace(action, argv=argv)

                for target, diagnostic_token in (
                    ("early", b"./bootstrap"),
                    ("replace-bootstrap", b"bootstrap"),
                    ("foreign-sdk", b"TargetConditionals.h"),
                ):
                    with self.subTest(target=target):
                        selected_actions = (
                            (bootstrap_action, change_target(build, target))
                            if target == "replace-bootstrap"
                            else (change_target(bootstrap_action, target), build)
                        )
                        rewrite(replace(profile, actions=(*selected_actions, *rest)))
                        status, refusal = self._invoke(authorized())
                        self.assertNotEqual(status, 0, refusal)
                        message = refusal["error"]["message"]
                        self.assertIn("retained.execution.command-failed", message)
                        run = Path(message.rsplit("; retained run: ", 1)[1])
                        diagnostic = json.loads(
                            (run / "command-diagnostics.json").read_bytes()
                        )
                        stream = BlobRef.from_dict(
                            diagnostic["command_observations"][-1]["stderr"]
                        )
                        errors = store.get_bytes(stream)
                        self.assertIn(diagnostic_token, errors)
                        self.assertNotIn(b"unexpected SDK header was readable", errors)

                argv = tuple(
                    "denied" if arg == "compile" else arg for arg in build.argv
                )
                rewrite(
                    replace(
                        profile,
                        actions=(bootstrap_action, replace(build, argv=argv), *rest),
                    )
                )
                status, refusal = self._invoke(authorized())
                self.assertNotEqual(status, 0, refusal)
                message = refusal["error"]["message"]
                self.assertIn("retained.execution.command-failed", message)
                run = Path(message.rsplit("; retained run: ", 1)[1])
                diagnostic = json.loads((run / "command-diagnostics.json").read_bytes())
                stream = BlobRef.from_dict(
                    diagnostic["command_observations"][1]["stderr"]
                )
                self.assertIn(b"/usr/bin/true", store.get_bytes(stream))
                self.assertIn(b"Operation not permitted", store.get_bytes(stream))
                for reference in receipt.records:
                    store.verify(reference)

    def test_wrapped_mixed_asset_lifecycle_repeat_relocation_and_invalidation(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="retained-mixed-22-") as temporary:
            root = Path(temporary).resolve()
            init_obs, binding_ctx, env_ctx = self._run_with_env(root)
            with binding_ctx, env_ctx:
                project, provider_lock = _author_wrapped_mixed_project(
                    root, self._invoke, init_obs
                )

                # Confirm initial conversion stage is WRAPPED.
                state = FilesystemConversionAuthorityStore(project).load_optional()
                self.assertIsNotNone(state)
                assert state is not None
                self.assertEqual(state.stage, ConversionAuthorityStage.WRAPPED)

                # 1. Ordinary rebuild and --retained-source still refuse at WRAPPED.
                status, err = self._invoke(
                    [
                        "rebuild",
                        ".",
                        "--project",
                        str(project),
                        "--allow-host-execution",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertEqual(
                    err["error"]["code"], "rebuild.conversion_authority_not_qualified"
                )
                status, err_small = self._invoke(
                    [
                        "rebuild",
                        ".",
                        "--project",
                        str(project),
                        "--retained-source",
                        "original",
                        "--retained-source-plan",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertEqual(
                    err_small["error"]["code"],
                    "rebuild.conversion_authority_not_qualified",
                )

                # 2. Read-only rebuild --retained-project-plan succeeds at WRAPPED.
                before = _tree_snapshot(project)
                rebuild_selectors = [
                    "--project",
                    str(project),
                    "--retained-project",
                    "manifest.json",
                    "--retained-project-profile",
                    "build/profile.json",
                ]
                status, env = self._invoke(
                    ["rebuild", ".", *rebuild_selectors, "--retained-project-plan"]
                )
                self.assertEqual(status, 0, env)
                self.assertEqual(_tree_snapshot(project), before)
                self.assertEqual(env["result"]["authority_mode"], "retained-project")

                # 3. Read-only package plan succeeds at WRAPPED without mutation.
                pkg_selectors = [
                    *rebuild_selectors,
                    "--provider-lock",
                    provider_lock,
                    "--build-dir",
                    str(root / "generated-1"),
                    "--obj-dir",
                    str(root / "objects-1"),
                ]
                status, plan_env = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *pkg_selectors,
                        "--retained-project-plan",
                    ]
                )
                self.assertEqual(status, 0, plan_env)
                self.assertEqual(_tree_snapshot(project), before)
                plan = plan_env["result"]
                self.assertFalse(plan["package_qualified"])
                plan_id = plan.get("plan_identity") or plan["authorization_identity"]

                # 4. Wrong authorization identity refuses fail-closed before execution.
                status, wrong_auth = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *pkg_selectors,
                        "--authorize-retained-project",
                        "sha256:" + "0" * 64,
                        "--allow-host-execution",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(wrong_auth["ok"])

                # 5. Execute build + tests + docs + acceptance + ZIP (Run 1).
                status, run1_env = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *pkg_selectors,
                        "--authorize-retained-project",
                        plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertEqual(status, 0, run1_env)
                run1 = run1_env["result"]
                self.assertTrue(run1["admitted"])
                self.assertTrue(run1["package_qualified"])
                self.assertFalse(run1["conversion_advanced"])
                self.assertFalse(run1["release_authorized"])
                self.assertEqual(run1["source_authority"], "original")

                # Conversion authority MUST remain WRAPPED.
                after_state = FilesystemConversionAuthorityStore(
                    project
                ).load_optional()
                assert after_state is not None
                self.assertEqual(after_state.stage, ConversionAuthorityStage.WRAPPED)

                # Retained package MUST NOT parse as generated PackageResult.
                pkg1 = RetainedProjectPackageResult.from_dict(
                    run1["retained_package"]["result"]
                )
                with self.assertRaises(ValueError):
                    PackageResult.from_dict(pkg1.to_dict())

                # Verify binary asset, executable, docs, and receipt in ZIP.
                cas1 = FileSystemCAS(Path(run1["custody_root"]), create=False)
                zip_bytes_1 = cas1.get_bytes(pkg1.artifacts[0].blob)
                with zipfile.ZipFile(io.BytesIO(zip_bytes_1)) as opened:
                    self.assertEqual(opened.read("logo.bin"), BINARY_ASSET_BYTES)
                    self.assertEqual(
                        opened.read("app.bin"), (project / "tools/runner").read_bytes()
                    )
                    self.assertEqual(
                        opened.read("docs.txt"),
                        b"Mixed source, binary asset, and dependency retained suite.\n",
                    )
                    self.assertEqual(
                        json.loads(opened.read(".literate-ai/receipt.json")),
                        run1["retained_receipt"],
                    )
                    self.assertNotIn("test-result.json", opened.namelist())

                def _payload_snapshot(archive_bytes: bytes) -> dict[str, bytes]:
                    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as opened:
                        return {
                            name: opened.read(name)
                            for name in sorted(opened.namelist())
                            if not name.startswith(".literate-ai/")
                            or name.startswith(".literate-ai/locks/")
                            or name.startswith(".literate-ai/specifications/")
                            or name
                            in {
                                ".literate-ai/input-manifest.json",
                                ".literate-ai/output-manifest.json",
                                ".literate-ai/package-manifest.json",
                            }
                        }

                payload_1 = _payload_snapshot(zip_bytes_1)

                # 6. Repeat run preserves plan identity and payload/manifests.
                pkg_selectors_2 = [
                    *rebuild_selectors,
                    "--provider-lock",
                    provider_lock,
                    "--build-dir",
                    str(root / "generated-2"),
                    "--obj-dir",
                    str(root / "objects-2"),
                ]
                status, run2_env = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *pkg_selectors_2,
                        "--authorize-retained-project",
                        plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertEqual(status, 0, run2_env)
                pkg2 = RetainedProjectPackageResult.from_dict(
                    run2_env["result"]["retained_package"]["result"]
                )
                cas2 = FileSystemCAS(
                    Path(run2_env["result"]["custody_root"]), create=False
                )
                zip_bytes_2 = cas2.get_bytes(pkg2.artifacts[0].blob)
                self.assertEqual(_payload_snapshot(zip_bytes_2), payload_1)
                self.assertEqual(
                    run2_env["result"]["plan_identity"], run1["plan_identity"]
                )

                # 7. Relocation preserves plan identity and package payload.
                relocated = root / "relocated-dir" / "wrapped-mixed-moved"
                relocated.parent.mkdir(parents=True)
                shutil.move(str(project), str(relocated))
                reloc_selectors = [
                    "--project",
                    str(relocated),
                    "--retained-project",
                    "manifest.json",
                    "--retained-project-profile",
                    "build/profile.json",
                    "--provider-lock",
                    provider_lock,
                    "--build-dir",
                    str(root / "generated-reloc"),
                    "--obj-dir",
                    str(root / "objects-reloc"),
                ]
                status, reloc_plan_env = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--retained-project-plan",
                    ]
                )
                self.assertEqual(status, 0, reloc_plan_env)
                reloc_plan_id = (
                    reloc_plan_env["result"].get("plan_identity")
                    or reloc_plan_env["result"]["authorization_identity"]
                )
                self.assertEqual(reloc_plan_id, plan_id)
                status, reloc_run_env = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--authorize-retained-project",
                        reloc_plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertEqual(status, 0, reloc_run_env)
                pkg_reloc = RetainedProjectPackageResult.from_dict(
                    reloc_run_env["result"]["retained_package"]["result"]
                )
                cas_reloc = FileSystemCAS(
                    Path(reloc_run_env["result"]["custody_root"]), create=False
                )
                self.assertEqual(
                    _payload_snapshot(cas_reloc.get_bytes(pkg_reloc.artifacts[0].blob)),
                    payload_1,
                )

                # 8. Adversarial stale binary asset invalidation refuses fail-closed!
                asset_path = relocated / "assets/logo.bin"
                asset_path.write_bytes(BINARY_ASSET_BYTES + b"\xff")
                status, stale_asset = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--authorize-retained-project",
                        reloc_plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(stale_asset["ok"])
                asset_path.write_bytes(BINARY_ASSET_BYTES)

                # 9. Adversarial stale dependency invalidation refuses fail-closed!
                dep_path = relocated / "deps/dep-lock.txt"
                dep_path.write_bytes(DEPENDENCY_LOCK_BYTES + b"dep:extra=0.0.1\n")
                status, stale_dep = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--authorize-retained-project",
                        reloc_plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(stale_dep["ok"])
                dep_path.write_bytes(DEPENDENCY_LOCK_BYTES)

                # 10. Extra untracked file in an admitted root refuses fail-closed!
                stray = relocated / "assets/stray.bin"
                stray.write_bytes(b"unreviewed")
                status, extra_err = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--retained-project-plan",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(extra_err["ok"])
                stray.unlink()

                # 10b. Mutated profile refuses fail-closed!
                profile_path = relocated / "build/profile.json"
                original_profile = profile_path.read_bytes()
                profile_path.write_bytes(original_profile + b"\n")
                status, profile_err = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--authorize-retained-project",
                        reloc_plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(profile_err["ok"])
                profile_path.write_bytes(original_profile)

                # 10c. Wrong target refuses fail-closed!
                status, target_err = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *reloc_selectors,
                        "--target",
                        "wrong-target",
                        "--retained-project-plan",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(target_err["ok"])

                # 11. Unauthorized conversion-stage advance refuses fail-closed!
                status, adv_err = self._invoke(
                    [
                        "project",
                        "convert-stage",
                        "advance",
                        "--to",
                        "retained",
                        "--project",
                        str(relocated),
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(adv_err["ok"])
                still_wrapped = FilesystemConversionAuthorityStore(
                    relocated
                ).load_optional()
                assert still_wrapped is not None
                self.assertEqual(still_wrapped.stage, ConversionAuthorityStage.WRAPPED)

    def test_failed_test_refuses_admission_and_packaging_at_wrapped_stage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="retained-mixed-fail-22-") as temporary:
            root = Path(temporary).resolve()
            init_obs, binding_ctx, env_ctx = self._run_with_env(root)
            with binding_ctx, env_ctx:
                project, provider_lock = _author_wrapped_mixed_project(
                    root, self._invoke, init_obs, fail_test=True
                )
                selectors = [
                    "--project",
                    str(project),
                    "--retained-project",
                    "manifest.json",
                    "--retained-project-profile",
                    "build/profile.json",
                    "--provider-lock",
                    provider_lock,
                    "--build-dir",
                    str(root / "generated"),
                    "--obj-dir",
                    str(root / "objects"),
                ]
                status, plan_env = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *selectors,
                        "--retained-project-plan",
                    ]
                )
                self.assertEqual(status, 0, plan_env)
                plan_id = (
                    plan_env["result"].get("plan_identity")
                    or plan_env["result"]["authorization_identity"]
                )
                status, failed = self._invoke(
                    [
                        "package",
                        "retained-project",
                        *selectors,
                        "--authorize-retained-project",
                        plan_id,
                        "--allow-host-execution",
                    ]
                )
                self.assertNotEqual(status, 0)
                self.assertFalse(failed["ok"])
                state = FilesystemConversionAuthorityStore(project).load_optional()
                assert state is not None
                self.assertEqual(state.stage, ConversionAuthorityStage.WRAPPED)


if __name__ == "__main__":
    unittest.main()
