from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.execution_dispatch import ExecutionDispatchAdapterError
from literate_ai.adapters.remote_execution import (
    acknowledge_remote_evidence_cleanup,
    cleanup_acknowledgement_identity,
    materialize_and_execute,
    remote_control_summary,
)
from literate_ai.adapters.source_materialization import CapturedSourceArchive
from literate_ai.adapters.ssh_execution import SshLifecycleRequestHandler
from literate_ai.adapters.ssh_transport import (
    MAX_SSH_OUTPUT_BYTES,
    SshProcessResult,
    SshTransportError,
)
from literate_ai.contracts import (
    ContentIdentity,
    ContentReference,
    DispatchResultStatus,
    ExecutionDispatchRequest,
    ExecutionDispatchResult,
    ExecutionRequirements,
    ExecutionSourceMaterialization,
    ExecutionSourceMaterializationKind,
    ExecutionWorker,
    ExecutionWorkerKind,
    HashAlgorithm,
    LifecycleDispatchAction,
    NvidiaProbeStatus,
    ObservedExecutionEnvironment,
    RemoteExecutionControlResult,
    RemoteLifecycleEvidenceManifest,
    WorkerHardwareObservation,
    canonical_identity,
    canonical_json_bytes,
)


def identity(character: str) -> ContentIdentity:
    return ContentIdentity(HashAlgorithm.SHA256, character * 64)


def worker() -> ExecutionWorker:
    return ExecutionWorker(
        "ssh",
        ExecutionWorkerKind.SSH,
        endpoint="user@host",
        workspace="~/literate-ai",
        requirements=ExecutionRequirements(os_family="linux"),
    )


def request() -> ExecutionDispatchRequest:
    selected = worker()
    return ExecutionDispatchRequest(
        LifecycleDispatchAction.BUILD,
        "component://example/app",
        "components/app",
        "host",
        ("+flavor://example/os-linux",),
        selected.identity,
        selected.requirements,
        (),
        (),
        identity("1"),
        identity("2"),
        identity("3"),
        identity("4"),
        identity("5"),
        identity("6"),
        identity("7"),
        None,
        30,
    )


def observation() -> WorkerHardwareObservation:
    return WorkerHardwareObservation(
        "local-probe",
        "2026-08-12T00:00:00Z",
        "linux",
        "ubuntu",
        "24.04",
        "x86_64",
        4,
        8,
        16384,
        (),
        NvidiaProbeStatus.ABSENT,
    )


class RecordingRunner:
    def __init__(
        self,
        result: ExecutionDispatchResult,
        dispatch_request: ExecutionDispatchRequest,
        materialization: ExecutionSourceMaterialization,
    ) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.timeouts: list[float] = []
        self.executed = False
        manifest = RemoteLifecycleEvidenceManifest(
            dispatch_request.identity,
            dispatch_request.authority_identity,
            result.worker_identity,
            materialization.identity,
            dispatch_request.source_identity,
            dispatch_request.specification_identity,
            dispatch_request.flavor_identity,
            dispatch_request.toolchain_identity,
            dispatch_request.source_index_identity,
            dispatch_request.model_scope_identity,
            dispatch_request.action.value,
            result.status.value,
            result.evidence_identity,
            canonical_identity(result.observed_environment.to_dict()),
            result.artifact_reference.identity,
            False,
            (),
            (),
            None,
            "0" * 32,
        )
        self.result = replace(
            result,
            evidence_manifest=manifest,
            evidence_reference=ContentReference(
                "remote-lifecycle-evidence",
                "staged:remote-evidence.tar.gz",
                identity("d"),
            ),
        )
        self.control = RemoteExecutionControlResult.from_dispatch_result(
            self.result,
            manifest_size=len(
                canonical_json_bytes(self.result.evidence_manifest.to_dict())
            ),
            bundle_size=4096,
            redacted_summary="completed",
        )
        self.expected_ack = cleanup_acknowledgement_identity(
            request_identity=dispatch_request.identity,
            manifest_identity=manifest.identity,
            bundle_identity=self.result.evidence_reference.identity,
            cleanup_token=manifest.cleanup_token,
        )

    def run(self, argv, *, cwd, timeout_seconds):
        self.calls.append(tuple(argv))
        self.timeouts.append(timeout_seconds)
        if len(self.calls) == 6:
            self.executed = True
            output = canonical_json_bytes(
                {
                    "schema": "literate-ai/cli-result@1",
                    "ok": True,
                    "command": "worker.execute",
                    "result": self.control.to_dict(),
                }
            )
            return SshProcessResult(0, output, b"")
        if self.executed and argv[0] != "scp":
            assert self.result.evidence_manifest is not None
            assert self.result.evidence_reference is not None
            output = canonical_json_bytes(
                {
                    "schema": "literate-ai/cli-result@1",
                    "ok": True,
                    "command": "worker.acknowledge",
                    "result": {
                        "status": "cleaned",
                        "manifest_identity": (
                            self.result.evidence_manifest.identity.uri
                        ),
                        "bundle_identity": self.result.evidence_reference.identity.uri,
                        "acknowledgement_identity": self.expected_ack.uri,
                    },
                }
            )
            return SshProcessResult(0, output, b"")
        return SshProcessResult(0, b"", b"")


class RetryingCustodyRunner(RecordingRunner):
    def __init__(
        self,
        result: ExecutionDispatchResult,
        dispatch_request: ExecutionDispatchRequest,
        materialization: ExecutionSourceMaterialization,
        *,
        download_failures: int,
        acknowledgement_failures: int,
    ) -> None:
        super().__init__(result, dispatch_request, materialization)
        self.download_failures = download_failures
        self.acknowledgement_failures = acknowledgement_failures

    def run(self, argv, *, cwd, timeout_seconds):
        completed = super().run(argv, cwd=cwd, timeout_seconds=timeout_seconds)
        if self.executed and argv[0] == "scp" and self.download_failures:
            self.download_failures -= 1
            Path(argv[-1]).write_bytes(b"partial disconnected transfer")
            return SshProcessResult(1, b"", b"disconnected")
        if (
            self.executed
            and argv[0] != "scp"
            and len(self.calls) > 6
            and self.acknowledgement_failures
        ):
            self.acknowledgement_failures -= 1
            return SshProcessResult(1, b"", b"acknowledgement disconnected")
        return completed


class LocalStubSshRunner:
    """Real local filesystem + receiver runner exercising the full SSH custody wire."""

    def __init__(
        self,
        remote_home: Path,
        rebuild,
        *,
        mutate_control=None,
        mutate_download=None,
        mutate_execute_result=None,
        download_failures: int = 0,
        ack_drops_after_cleanup: int = 0,
        spoof_ack_identity: ContentIdentity | None = None,
        ack_transport_error: SshTransportError | None = None,
    ) -> None:
        self.remote_home = remote_home
        self.rebuild = rebuild
        self.mutate_control = mutate_control
        self.mutate_download = mutate_download
        self.mutate_execute_result = mutate_execute_result
        self.download_failures = download_failures
        self.ack_drops_after_cleanup = ack_drops_after_cleanup
        self.spoof_ack_identity = spoof_ack_identity
        self.ack_transport_error = ack_transport_error
        self.calls: list[tuple[str, ...]] = []
        self.ack_calls = 0
        self.download_calls = 0
        self.last_control_stdout: bytes = b""
        self.last_manifest: RemoteLifecycleEvidenceManifest | None = None
        self.incoming_path: Path | None = None
        self.workspace_path: Path | None = None
        self.ticket_path: Path | None = None

    def _map_remote(self, remote_path: str) -> Path:
        normalized = remote_path.strip()
        if normalized.startswith('"$HOME"/'):
            normalized = normalized.removeprefix('"$HOME"/')
        normalized = normalized.strip('"').strip("'")
        if normalized.startswith("~/"):
            normalized = normalized.removeprefix("~/")
        elif normalized.startswith("/"):
            normalized = normalized.lstrip("/")
        return (self.remote_home / normalized).resolve()

    def _extract_var(self, script: str, name: str) -> Path:
        match = re.search(rf"{name}=([^;\n]+)", script)
        assert match is not None, f"missing {name} in {script}"
        return self._map_remote(match.group(1))

    def run(self, argv, *, cwd, timeout_seconds):
        self.calls.append(tuple(argv))
        if argv[0] == "scp":
            source, destination = argv[-2], argv[-1]
            if ":" in destination and not Path(destination).is_absolute():
                remote_target = self._map_remote(destination.split(":", 1)[1])
                remote_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, remote_target)
                return SshProcessResult(0, b"", b"")
            self.download_calls += 1
            if self.download_failures:
                self.download_failures -= 1
                Path(destination).write_bytes(b"partial")
                return SshProcessResult(1, b"", b"transient scp failure")
            remote_source = self._map_remote(source.split(":", 1)[1])
            shutil.copyfile(remote_source, destination)
            if self.mutate_download is not None:
                self.mutate_download(Path(destination))
            return SshProcessResult(0, b"", b"")

        script = argv[-1]
        if "mkdir -- " in script:
            incoming = self._extract_var(script, "incoming")
            self.incoming_path = incoming
            incoming.mkdir(parents=True, exist_ok=False)
            return SshProcessResult(0, b"", b"")

        if "worker execute" in script:
            incoming = self._extract_var(script, "incoming")
            workspace = self._extract_var(script, "workspace")
            cas = self._extract_var(script, "cas")
            evidence = self._extract_var(script, "evidence")
            ticket = self._extract_var(script, "cleanup_ticket")
            self.incoming_path = incoming
            self.workspace_path = workspace
            self.ticket_path = ticket
            selected = ExecutionWorker.from_dict(
                json.loads((incoming / "worker.json").read_text(encoding="utf-8"))
            )
            incoming_request = ExecutionDispatchRequest.from_dict(
                json.loads((incoming / "request.json").read_text(encoding="utf-8"))
            )
            materialization = ExecutionSourceMaterialization.from_dict(
                json.loads(
                    (incoming / "materialization.json").read_text(encoding="utf-8")
                )
            )
            with patch(
                "literate_ai.adapters.remote_execution.probe_worker_capabilities",
                return_value=observation(),
            ):
                result = materialize_and_execute(
                    selected,
                    incoming_request,
                    materialization,
                    archive=incoming / "source.tar.gz",
                    workspace=workspace,
                    cas_root=cas,
                    rebuild=self.rebuild,
                    evidence_output=evidence,
                    cleanup_ticket=ticket,
                )
            assert result.evidence_manifest is not None
            self.last_manifest = result.evidence_manifest
            control = RemoteExecutionControlResult.from_dispatch_result(
                result,
                manifest_size=len(
                    canonical_json_bytes(result.evidence_manifest.to_dict())
                ),
                bundle_size=evidence.stat().st_size,
                redacted_summary=remote_control_summary(result),
            )
            control_dict = control.to_dict()
            if self.mutate_control is not None:
                control_dict = self.mutate_control(control_dict)
            stdout = canonical_json_bytes(
                {
                    "schema": "literate-ai/cli-result@1",
                    "ok": True,
                    "command": "worker.execute",
                    "result": control_dict,
                }
            )
            exit_code = 0 if result.status is DispatchResultStatus.PASSED else 1
            completed = SshProcessResult(exit_code, stdout, b"")
            if self.mutate_execute_result is not None:
                completed = self.mutate_execute_result(completed)
            self.last_control_stdout = completed.stdout
            return completed

        if "worker acknowledge" in script:
            self.ack_calls += 1
            if self.ack_transport_error is not None:
                raise self.ack_transport_error
            incoming = self._extract_var(script, "incoming")
            ticket = self._extract_var(script, "ticket")
            acks = self._extract_var(script, "acks")
            manifest_match = re.search(
                r"--manifest-identity\s+'?(sha256:[0-9a-f]{64})'?", script
            )
            bundle_match = re.search(
                r"--bundle-identity\s+'?(sha256:[0-9a-f]{64})'?", script
            )
            assert manifest_match is not None and bundle_match is not None
            manifest_id = ContentIdentity.parse_uri(manifest_match.group(1))
            bundle_id = ContentIdentity.parse_uri(bundle_match.group(1))
            ack_id = acknowledge_remote_evidence_cleanup(
                ticket,
                manifest_identity=manifest_id,
                bundle_identity=bundle_id,
                acknowledgement_root=acks,
            )
            shutil.rmtree(incoming, ignore_errors=True)
            if self.ack_drops_after_cleanup:
                self.ack_drops_after_cleanup -= 1
                return SshProcessResult(255, b"", b"connection reset after cleanup")
            reported_ack = (
                self.spoof_ack_identity
                if self.spoof_ack_identity is not None
                else ack_id
            )
            output = canonical_json_bytes(
                {
                    "schema": "literate-ai/cli-result@1",
                    "ok": True,
                    "command": "worker.acknowledge",
                    "result": {
                        "status": "cleaned",
                        "manifest_identity": manifest_id.uri,
                        "bundle_identity": bundle_id.uri,
                        "acknowledgement_identity": reported_ack.uri,
                    },
                }
            )
            return SshProcessResult(0, output, b"")

        raise AssertionError(f"unexpected SSH command: {argv}")


class SshExecutionTests(unittest.TestCase):
    def test_handler_stages_four_files_and_returns_one_typed_result(self) -> None:
        for transport in ("ssh", "private-route"):
            with self.subTest(transport=transport):
                self._assert_staged_custody_transport(transport)

    def _assert_staged_custody_transport(self, transport: str) -> None:
        selected = replace(worker(), transport=transport)
        dispatch_request = replace(request(), worker_identity=selected.identity)
        reference = ContentReference(
            "artifact-export", "litai-worker-cas:sha256:" + "8" * 64, identity("8")
        )
        result = ExecutionDispatchResult(
            dispatch_request.identity,
            selected.identity,
            "task",
            DispatchResultStatus.PASSED,
            ObservedExecutionEnvironment(
                "linux",
                "24.04",
                "x86_64",
                8,
                16384,
                toolchain_identities=(identity("5"),),
            ),
            0,
            reference,
            identity("9"),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "source.tar.gz"
            archive.write_bytes(b"archive")
            materialization = ExecutionSourceMaterialization(
                ExecutionSourceMaterializationKind.ARCHIVE,
                dispatch_request.identity,
                identity("a"),
                archive_reference=ContentReference(
                    "source-archive", "staged:source.tar.gz", identity("b")
                ),
            )
            runner = RecordingRunner(result, dispatch_request, materialization)
            with (
                patch(
                    "literate_ai.adapters.ssh_execution.capture_source_archive",
                    return_value=CapturedSourceArchive(archive, materialization),
                ),
                patch(
                    "literate_ai.adapters.ssh_execution.load_and_import_remote_evidence_bundle",
                    return_value=(runner.result.evidence_manifest, identity("f"), ()),
                ),
            ):
                actual = SshLifecycleRequestHandler(runner).execute(
                    selected,
                    dispatch_request,
                    cwd=root,
                    deadline_monotonic=time.monotonic() + 5,
                )

        self.assertEqual(actual.request_identity, result.request_identity)
        self.assertIsNotNone(actual.custody_receipt)
        self.assertEqual(len(runner.calls), 8)
        self.assertTrue(all(0 < value <= 5 for value in runner.timeouts))
        self.assertEqual(runner.calls[0][0], transport)
        self.assertTrue(all(call[0] == "scp" for call in runner.calls[1:5]))
        self.assertEqual(runner.calls[5][0], transport)
        self.assertEqual(runner.calls[6][0], "scp")
        for call in (*runner.calls[1:5], runner.calls[6]):
            self.assertEqual("-S" in call, transport != "ssh")
            if transport != "ssh":
                self.assertEqual(call[1:3], ("-S", transport))
        self.assertEqual(runner.calls[7][0], transport)
        self.assertTrue(
            all(
                any("user@host" in argument for argument in call)
                for call in runner.calls
            )
        )
        self.assertFalse(
            any(
                dispatch_request.component in argument
                for call in runner.calls
                for argument in call
            )
        )
        staged = [argument for argument in runner.calls[1] if "requests/" in argument]
        self.assertEqual(len(staged), 1)
        run_key = staged[0].split("requests/", 1)[1].split("/", 1)[0]
        self.assertTrue(run_key.startswith(dispatch_request.identity.digest[:24] + "-"))
        self.assertEqual(len(run_key), 37)

    def test_handler_fails_closed_without_cleanup_when_transfer_never_arrives(
        self,
    ) -> None:
        selected = worker()
        dispatch_request = request()
        result = ExecutionDispatchResult(
            dispatch_request.identity,
            selected.identity,
            "task",
            DispatchResultStatus.PASSED,
            ObservedExecutionEnvironment(
                "linux",
                "24.04",
                "x86_64",
                8,
                16384,
                toolchain_identities=(identity("5"),),
            ),
            0,
            ContentReference(
                "artifact-export",
                "litai-worker-cas:sha256:" + "8" * 64,
                identity("8"),
            ),
            identity("9"),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "source.tar.gz"
            archive.write_bytes(b"archive")
            materialization = ExecutionSourceMaterialization(
                ExecutionSourceMaterializationKind.ARCHIVE,
                dispatch_request.identity,
                identity("a"),
                archive_reference=ContentReference(
                    "source-archive", "staged:source.tar.gz", identity("b")
                ),
            )
            runner = RetryingCustodyRunner(
                result,
                dispatch_request,
                materialization,
                download_failures=3,
                acknowledgement_failures=0,
            )
            with (
                patch(
                    "literate_ai.adapters.ssh_execution.capture_source_archive",
                    return_value=CapturedSourceArchive(archive, materialization),
                ),
                self.assertRaises(ExecutionDispatchAdapterError) as raised,
            ):
                SshLifecycleRequestHandler(runner).execute(
                    selected, dispatch_request, cwd=root
                )

        self.assertEqual(raised.exception.code, "execution.ssh_transport_phase_failed")
        self.assertEqual(len(runner.calls), 9)
        self.assertTrue(all(call[0] == "scp" for call in runner.calls[6:]))

    def _project_fixture(self, root: Path) -> Path:
        project = root / "project"
        project.mkdir()
        (project / "component.md").write_text("# app\n", encoding="utf-8")
        return project

    def _simple_rebuild(self, *, extra_files: int = 0):
        def rebuild(**values):
            custody = values["custody"]
            custody.runtime_root.mkdir(parents=True, exist_ok=True)
            artifact = custody.runtime_root / "app.bin"
            artifact.write_bytes(b"compiled-binary")
            if extra_files:
                padding = "p" * 160
                evidence_dir = custody.cache_directories.obj_dir / padding
                evidence_dir.mkdir(parents=True, exist_ok=True)
                for index in range(extra_files):
                    (evidence_dir / f"evidence-cell-{index:04d}.txt").write_bytes(b"x")
            return {
                "artifact": str(artifact),
                "execution_command": {
                    "argv": [sys.executable, str(artifact)],
                    "environment": {},
                },
                "observed_toolchain_identities": [identity("5").uri],
                "runtime_root": str(custody.runtime_root),
            }

        return rebuild

    def test_oversized_inline_manifest_stays_below_one_mib_control_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = self._project_fixture(root)
            remote_home = root / "remote-home"
            remote_home.mkdir()
            obj_dir = root / "coordinator-obj"
            runner = LocalStubSshRunner(
                remote_home, self._simple_rebuild(extra_files=3000)
            )
            with patch.dict(os.environ, {"OBJ_DIR": str(obj_dir)}):
                actual = SshLifecycleRequestHandler(runner).execute(
                    worker(), replace(request(), timeout_seconds=180), cwd=project
                )

            assert runner.last_manifest is not None
            inline_manifest_bytes = len(
                canonical_json_bytes(runner.last_manifest.to_dict())
            )
            self.assertGreater(inline_manifest_bytes, MAX_SSH_OUTPUT_BYTES)
            self.assertLess(len(runner.last_control_stdout), MAX_SSH_OUTPUT_BYTES)
            self.assertEqual(actual.status, DispatchResultStatus.PASSED)
            self.assertIsNotNone(actual.custody_receipt)
            self.assertEqual(runner.ack_calls, 1)
            assert runner.workspace_path is not None
            assert runner.incoming_path is not None
            assert runner.ticket_path is not None
            self.assertFalse(runner.workspace_path.exists())
            self.assertFalse(runner.incoming_path.exists())
            self.assertFalse(runner.ticket_path.exists())
            manifest_cas = (
                obj_dir
                / "remote-evidence-cas"
                / "manifests"
                / "sha256"
                / f"{runner.last_manifest.identity.digest}.json"
            )
            self.assertTrue(manifest_cas.is_file())

    def test_tampered_bundle_and_mismatched_control_sizes_fail_without_cleanup(
        self,
    ) -> None:
        cases = (
            (
                "tampered-bundle-bytes",
                None,
                lambda path: path.write_bytes(
                    bytes([path.read_bytes()[0] ^ 0xFF]) + path.read_bytes()[1:]
                ),
                "execution.remote_evidence_bundle_mismatch",
            ),
            (
                "wrong-bundle-size",
                lambda control: {**control, "bundle_size": control["bundle_size"] + 1},
                None,
                "execution.remote_evidence_bundle_size_mismatch",
            ),
            (
                "wrong-manifest-size",
                lambda control: {
                    **control,
                    "manifest_size": control["manifest_size"] + 1,
                },
                None,
                "execution.remote_evidence_manifest_size_mismatch",
            ),
            (
                "wrong-manifest-identity",
                lambda control: {
                    **control,
                    "manifest_identity": identity("e").to_dict(),
                },
                None,
                "execution.remote_evidence_manifest_mismatch",
            ),
        )
        for label, mutate_control, mutate_download, expected_code in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                project = self._project_fixture(root)
                remote_home = root / "remote-home"
                remote_home.mkdir()
                runner = LocalStubSshRunner(
                    remote_home,
                    self._simple_rebuild(),
                    mutate_control=mutate_control,
                    mutate_download=mutate_download,
                )
                with (
                    patch.dict(os.environ, {"OBJ_DIR": str(root / "obj")}),
                    self.assertRaises(ExecutionDispatchAdapterError) as raised,
                ):
                    SshLifecycleRequestHandler(runner).execute(
                        worker(), request(), cwd=project
                    )
                self.assertEqual(raised.exception.code, expected_code)
                self.assertEqual(runner.ack_calls, 0)
                assert runner.workspace_path is not None
                assert runner.ticket_path is not None
                self.assertTrue(runner.workspace_path.exists())
                self.assertTrue(runner.ticket_path.exists())

    def test_oversized_malformed_or_contradictory_controls_fail_before_download(
        self,
    ) -> None:
        cases = (
            (
                "oversized-control-stdout",
                lambda _completed: SshProcessResult(
                    0, b"x" * (MAX_SSH_OUTPUT_BYTES + 1), b""
                ),
                "execution.ssh_output_too_large",
            ),
            (
                "malformed-control-json",
                lambda _completed: SshProcessResult(0, b"{not-json", b""),
                "execution.ssh_receiver_result_invalid",
            ),
            (
                "nonzero-exit-with-passed-control",
                lambda completed: SshProcessResult(1, completed.stdout, b""),
                "execution.ssh_receiver_status_mismatch",
            ),
        )
        for label, mutate_execute, expected_code in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                project = self._project_fixture(root)
                remote_home = root / "remote-home"
                remote_home.mkdir()
                runner = LocalStubSshRunner(
                    remote_home,
                    self._simple_rebuild(),
                    mutate_execute_result=mutate_execute,
                )
                with (
                    patch.dict(os.environ, {"OBJ_DIR": str(root / "obj")}),
                    self.assertRaises(ExecutionDispatchAdapterError) as raised,
                ):
                    SshLifecycleRequestHandler(runner).execute(
                        worker(), request(), cwd=project
                    )
                self.assertEqual(raised.exception.code, expected_code)
                self.assertEqual(runner.download_calls, 0)
                self.assertEqual(runner.ack_calls, 0)

    def test_imported_manifest_authority_mismatch_fails_before_cleanup(self) -> None:
        selected = worker()
        dispatch_request = request()
        result = ExecutionDispatchResult(
            dispatch_request.identity,
            selected.identity,
            "task",
            DispatchResultStatus.PASSED,
            ObservedExecutionEnvironment(
                "linux",
                "24.04",
                "x86_64",
                8,
                16384,
                toolchain_identities=(identity("5"),),
            ),
            0,
            ContentReference(
                "artifact-export",
                "litai-worker-cas:sha256:" + "8" * 64,
                identity("8"),
            ),
            identity("9"),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "source.tar.gz"
            archive.write_bytes(b"archive")
            materialization = ExecutionSourceMaterialization(
                ExecutionSourceMaterializationKind.ARCHIVE,
                dispatch_request.identity,
                identity("a"),
                archive_reference=ContentReference(
                    "source-archive", "staged:source.tar.gz", identity("b")
                ),
            )
            wrong_materialization = ExecutionSourceMaterialization(
                ExecutionSourceMaterializationKind.ARCHIVE,
                dispatch_request.identity,
                identity("c"),
                archive_reference=ContentReference(
                    "source-archive", "staged:source.tar.gz", identity("b")
                ),
            )
            runner = RecordingRunner(result, dispatch_request, wrong_materialization)
            with (
                patch(
                    "literate_ai.adapters.ssh_execution.capture_source_archive",
                    return_value=CapturedSourceArchive(archive, materialization),
                ),
                patch(
                    "literate_ai.adapters.ssh_execution.load_and_import_remote_evidence_bundle",
                    return_value=(runner.result.evidence_manifest, identity("f"), ()),
                ),
                self.assertRaises(ExecutionDispatchAdapterError) as raised,
            ):
                SshLifecycleRequestHandler(runner).execute(
                    selected, dispatch_request, cwd=root
                )
        self.assertEqual(
            raised.exception.code, "execution.ssh_evidence_manifest_mismatch"
        )
        # 1 setup + 4 uploads + 1 execute + 1 download; no ack call.
        self.assertEqual(len(runner.calls), 7)

    def test_failure_diagnostic_preserved_and_redacted_through_custody_bundle(
        self,
    ) -> None:
        def failing_rebuild(**_values):
            raise RuntimeError(
                "Authorization: Bearer topsecretbearer99 api_key=sk-live-999 "
                "https://alice:hunter2@git.example.invalid/org/repo.git "
                "at /Users/alice/private/build.log"
            )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = self._project_fixture(root)
            remote_home = root / "remote-home"
            remote_home.mkdir()
            obj_dir = root / "obj"
            runner = LocalStubSshRunner(remote_home, failing_rebuild)
            with patch.dict(os.environ, {"OBJ_DIR": str(obj_dir)}):
                actual = SshLifecycleRequestHandler(runner).execute(
                    worker(), request(), cwd=project
                )

            self.assertEqual(actual.status, DispatchResultStatus.FAILED)
            self.assertIsNotNone(actual.custody_receipt)
            assert actual.evidence_manifest is not None
            assert actual.evidence_manifest.failure is not None
            self.assertEqual(
                actual.diagnostic_digest,
                actual.evidence_manifest.failure.identity.uri,
            )
            combined = (
                actual.stderr
                + actual.evidence_manifest.failure.message
                + runner.last_control_stdout.decode("utf-8")
            )
            for secret in (
                "topsecretbearer99",
                "sk-live-999",
                "hunter2",
                "/Users/alice/private",
            ):
                self.assertNotIn(secret, combined)
            self.assertIn("<redacted>", actual.evidence_manifest.failure.message)
            self.assertIn("<private-path>", actual.evidence_manifest.failure.message)
            self.assertEqual(runner.ack_calls, 1)

    def test_retry_idempotent_ack_replay_and_ack_security_controls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = self._project_fixture(root)
            remote_home = root / "remote-home"
            remote_home.mkdir()
            runner = LocalStubSshRunner(
                remote_home,
                self._simple_rebuild(),
                download_failures=2,
                ack_drops_after_cleanup=2,
            )
            with patch.dict(os.environ, {"OBJ_DIR": str(root / "obj")}):
                actual = SshLifecycleRequestHandler(runner).execute(
                    worker(), request(), cwd=project
                )
            self.assertEqual(actual.status, DispatchResultStatus.PASSED)
            self.assertIsNotNone(actual.custody_receipt)
            self.assertEqual(runner.download_calls, 3)
            self.assertEqual(runner.ack_calls, 3)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = self._project_fixture(root)
            remote_home = root / "remote-home"
            remote_home.mkdir()
            runner = LocalStubSshRunner(
                remote_home,
                self._simple_rebuild(),
                spoof_ack_identity=identity("f"),
            )
            with (
                patch.dict(os.environ, {"OBJ_DIR": str(root / "obj")}),
                self.assertRaises(ExecutionDispatchAdapterError) as raised,
            ):
                SshLifecycleRequestHandler(runner).execute(
                    worker(), request(), cwd=project
                )
            self.assertEqual(
                raised.exception.code, "execution.ssh_cleanup_acknowledgement_invalid"
            )
            self.assertEqual(runner.ack_calls, 3)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = self._project_fixture(root)
            remote_home = root / "remote-home"
            remote_home.mkdir()
            runner = LocalStubSshRunner(
                remote_home,
                self._simple_rebuild(),
                ack_transport_error=SshTransportError(
                    "execution.ssh_timed_out",
                    "SSH lifecycle exceeded its total deadline",
                ),
            )
            with (
                patch.dict(os.environ, {"OBJ_DIR": str(root / "obj")}),
                self.assertRaises(ExecutionDispatchAdapterError) as raised,
            ):
                SshLifecycleRequestHandler(runner).execute(
                    worker(), request(), cwd=project
                )
            self.assertEqual(raised.exception.code, "execution.ssh_timed_out")
            self.assertEqual(runner.ack_calls, 1)


if __name__ == "__main__":
    unittest.main()
