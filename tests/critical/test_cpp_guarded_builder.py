"""The C++ compiler cannot start without exact authorization."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.builders import (
    UNSANDBOXED_HOST_BUILD_PRIVILEGES,
    UNSANDBOXED_HOST_BUILD_PROFILE,
    BuildError,
    GuardedCppBuilder,
    canonical_tree_digest,
    discover_cpp_toolchain,
    executable_file_digest,
)
from literate_ai.adapters.builders import cpp as cpp_builder_module
from literate_ai.bootstrap.windows_images import observe_pe_architecture
from literate_ai.security import (
    AuthorizationRevocationSet,
    BuildRequest,
    OriginAttestation,
    SecurityPolicy,
)

DIGEST_B = "sha256:" + "b" * 64
DIGEST_C = "sha256:" + "c" * 64
NOW = datetime(2026, 8, 2, tzinfo=UTC)


class GuardedCppBuilderTests(unittest.TestCase):
    @staticmethod
    def toolchain():
        try:
            environment = None
            if os.name == "nt":
                # Require vendor setup to supply its own compiler variables,
                # including on CI jobs that preconfigure a developer shell.
                environment = {
                    name: value
                    for name, value in os.environ.items()
                    if name.casefold() not in {"include", "lib", "libpath"}
                }
                samples = []
                original_setup = cpp_builder_module._windows_msvc_environment

                def timed_setup(compiler, configured, **options):
                    before = {
                        name.casefold(): value for name, value in configured.items()
                    }
                    started = time.monotonic()
                    result = original_setup(compiler, configured, **options)
                    elapsed = time.monotonic() - started
                    after = {name.casefold(): value for name, value in result}
                    samples.append(
                        {
                            "vendor_setup_seconds": elapsed,
                            "timeout_seconds": options["timeout_seconds"],
                            "requested_target": options["requested_target"],
                            "vendor_fields_missing_before": all(
                                not before.get(name)
                                for name in ("include", "lib", "libpath")
                            ),
                            "vendor_fields_present_after": all(
                                after.get(name)
                                for name in ("include", "lib", "libpath", "path")
                            ),
                        }
                    )
                    return result

                started = time.monotonic()
                with patch.object(
                    cpp_builder_module, "_windows_msvc_environment", timed_setup
                ):
                    toolchain = discover_cpp_toolchain(environment)
                print(
                    "literate-ai-cpp-discovery "
                    + json.dumps(
                        {
                            "case": sys._getframe(1).f_code.co_name,
                            "toolchain_discovery_seconds": time.monotonic() - started,
                            "default_timeout_seconds": (
                                cpp_builder_module.DEFAULT_CPP_VERSION_TIMEOUT_SECONDS
                            ),
                            "compiler_family": toolchain.family,
                            "compiler_version": toolchain.version,
                            "compiler_digest": toolchain.executable_digest,
                            "toolchain_identity": toolchain.identity,
                            "vendor_calls": samples,
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
                return toolchain
            return discover_cpp_toolchain(environment)
        except BuildError as exc:
            if exc.code != "builder.cpp_toolchain_unavailable":
                raise
            raise unittest.SkipTest(str(exc)) from exc

    @staticmethod
    def request_and_authorization(source: Path, toolchain):
        source_digest = canonical_tree_digest(source)
        policy = SecurityPolicy(policy_digest=DIGEST_C)
        classification = policy.classify(
            effective_revision_digest=DIGEST_B,
            attestations=(
                OriginAttestation(
                    source_digest=source_digest,
                    signer="test",
                    trust_root="test",
                    signature_identity="test",
                    verified=True,
                ),
            ),
            findings=(),
        )
        request = BuildRequest(
            effective_revision_digest=DIGEST_B,
            source_bundle_digest=source_digest,
            builder_id=GuardedCppBuilder.builder_id,
            toolchain_digest=toolchain.identity,
            sandbox_profile=UNSANDBOXED_HOST_BUILD_PROFILE,
            requested_privileges=UNSANDBOXED_HOST_BUILD_PRIVILEGES,
            allowed_outputs=("native-executable",),
        )
        authorization = policy.authorize_build(
            classification,
            request,
            actor="test",
            reason="conformance build",
            issued_at=NOW,
            expires_at=NOW + timedelta(minutes=5),
            yolo_acknowledged=True,
        )
        return request, authorization

    def test_valid_authorization_builds_native_executable(self) -> None:
        toolchain = self.toolchain()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "main.cpp").write_text(
                "int answer();\nint main() { return answer() == 42 ? 0 : 1; }\n",
                encoding="utf-8",
            )
            (source / "answer.cpp").write_text(
                "int answer() { return 42; }\n", encoding="utf-8"
            )
            request, authorization = self.request_and_authorization(source, toolchain)
            artifact = GuardedCppBuilder(toolchain, AuthorizationRevocationSet()).build(
                request,
                authorization,
                source_root=source,
                artifact_store=root / "artifacts",
                now=NOW + timedelta(minutes=1),
            )
            self.assertTrue(
                (artifact.artifact_path / artifact.executable_file).is_file()
            )
            self.assertEqual(artifact.compiler_identity, toolchain.identity)
            self.assertEqual(
                toolchain.executable_digest,
                executable_file_digest(Path(toolchain.command[0])),
            )
            completed = subprocess.run(
                [str(artifact.artifact_path / artifact.executable_file)],
                cwd=artifact.artifact_path,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr.decode())

            if (
                os.name == "nt"
                and Path(toolchain.command[0]).name.casefold() == "cl.exe"
            ):
                # This is an explicit cross-target build assertion, never native
                # execution qualification for the other architecture. When the
                # vendor ships the companion compiler, prove its target follows
                # the selected command rather than its host PE image.
                compiler = Path(toolchain.command[0])
                target = "arm64" if compiler.parent.name.casefold() == "x64" else "x64"
                selected = compiler.parent.parent / target / "cl.exe"
                if selected.is_file():
                    configured = dict(os.environ, CXX=f'"{selected}"')
                    configured.pop("VSCMD_ARG_TGT_ARCH", None)
                    cross = discover_cpp_toolchain(configured)
                    request, authorization = self.request_and_authorization(
                        source, cross
                    )
                    product = GuardedCppBuilder(
                        cross, AuthorizationRevocationSet()
                    ).build(
                        request,
                        authorization,
                        source_root=source,
                        artifact_store=root / "cross-artifacts",
                        now=NOW + timedelta(minutes=1),
                    )
                    self.assertEqual(
                        observe_pe_architecture(
                            product.artifact_path / product.executable_file
                        ),
                        "arm64" if target == "arm64" else "x86_64",
                    )

    def test_source_drift_during_native_compilation_is_rejected(self) -> None:
        toolchain = self.toolchain()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            target = source / "main.cpp"
            target.write_text("int main() { return 0; }\n", encoding="utf-8")
            request, authorization = self.request_and_authorization(source, toolchain)
            real_run = cpp_builder_module._run_bounded_process

            def compile_then_mutate(*args, **kwargs):
                result = real_run(*args, **kwargs)
                target.write_text("int main() { return 1; }\n", encoding="utf-8")
                return result

            with patch.object(
                cpp_builder_module,
                "_run_bounded_process",
                side_effect=compile_then_mutate,
            ):
                with self.assertRaisesRegex(
                    BuildError, "changed during compilation"
                ) as error:
                    GuardedCppBuilder(toolchain, AuthorizationRevocationSet()).build(
                        request,
                        authorization,
                        source_root=source,
                        artifact_store=root / "artifacts",
                        now=NOW + timedelta(minutes=1),
                    )
            self.assertEqual(
                error.exception.code, "builder.source_changed_during_build"
            )

    def test_staged_native_artifact_rejects_undeclared_output_before_publish(
        self,
    ) -> None:
        toolchain = self.toolchain()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            (source / "main.cpp").write_text(
                "int main() { return 0; }\n", encoding="utf-8"
            )
            request, authorization = self.request_and_authorization(source, toolchain)
            real_match = cpp_builder_module._cached_native_artifact_matches

            def inject_undeclared_output(staging, *args, **kwargs):
                (staging / "undeclared.txt").write_text("rogue\n", encoding="utf-8")
                return real_match(staging, *args, **kwargs)

            with patch.object(
                cpp_builder_module,
                "_cached_native_artifact_matches",
                side_effect=inject_undeclared_output,
            ):
                with self.assertRaises(BuildError) as error:
                    GuardedCppBuilder(toolchain, AuthorizationRevocationSet()).build(
                        request,
                        authorization,
                        source_root=source,
                        artifact_store=root / "artifacts",
                        now=NOW + timedelta(minutes=1),
                    )

            self.assertEqual(error.exception.code, "builder.artifact_invalid")
            self.assertEqual(list((root / "artifacts").iterdir()), [])
