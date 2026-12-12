"""Custody-gated terminal RUN release for managed SSH workers (#480)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from literate_ai._cache_lock import exclusive_cache_lock
from literate_ai.adapters import worker_lease_dispatch as lease_dispatch
from literate_ai.adapters import worker_lease_management as leases
from literate_ai.adapters import worker_provisioning as provisioner
from literate_ai.adapters.execution_dispatch import (
    ExecutionDispatchAdapterError,
    SshExecutionDispatcher,
)
from literate_ai.adapters.worker_registry import read_registry
from literate_ai.contracts import (
    ContentIdentity,
    ContentReference,
    DispatchResultStatus,
    ExecutionDispatchRequest,
    ExecutionDispatchResult,
    ExecutionRequirements,
    ExecutionWorker,
    ExecutionWorkerKind,
    LifecycleDispatchAction,
    ObservedExecutionEnvironment,
    RemoteEvidenceCustodyReceipt,
    RemoteFailureDiagnostic,
    RemoteLifecycleEvidenceManifest,
    canonical_identity,
)
from literate_ai.contracts.worker_provisioning import WorkerProvisioner


class WorkerTerminalRunReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.config = self.root / "config/worker-provisioner.json"
        self.state = self.root / "state/worker-provisioning"
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.state.mkdir(parents=True, exist_ok=True)
        self.catalog = self.root / "workers.json"
        self.mode = self.root / "mode"
        self.script = (
            Path(__file__).resolve().parents[1]
            / "support/fixtures_worker_lease_peer.py"
        )
        self.base_worker = ExecutionWorker(
            "lease-worker",
            ExecutionWorkerKind.SSH,
            endpoint="user@example.invalid",
            workspace="~/litai",
        )
        (self.root / "worker.json").write_text(
            json.dumps(self.base_worker.to_dict()), encoding="utf-8"
        )
        self.settings = WorkerProvisioner(
            (sys.executable, str(self.script), str(self.root), "allocate"),
            enabled=True,
            timeout_seconds=2,
            management_command=(
                sys.executable,
                str(self.script),
                str(self.root),
                "manage",
            ),
        )
        provisioner.configure(self.config, self.settings)
        self.env = {
            **os.environ,
            "LITAI_CONFIG_DIR": str(self.root / "config"),
            "LITAI_STATE_DIR": str(self.root / "state"),
        }

    def launch(self) -> ExecutionWorker:
        provisioner.provision(
            self.config,
            self.state,
            self.catalog,
            "lease-worker",
            "allocation-one",
            ExecutionRequirements(),
            "host",
            {},
            self.env,
        )
        return read_registry(self.catalog).workers[0]

    def record(self) -> dict:
        return provisioner.read_record(self.state / "lease-worker.json")

    def calls(self) -> list:
        return [
            json.loads(line)
            for line in (self.root / "calls").read_text(encoding="utf-8").splitlines()
        ]

    def make_request(
        self,
        worker: ExecutionWorker,
        *,
        action: LifecycleDispatchAction = LifecycleDispatchAction.RUN,
        timeout_seconds: int = 30,
    ) -> ExecutionDispatchRequest:
        digest = ContentIdentity.parse_uri("sha256:" + "1" * 64)
        artifact = (
            ContentReference(
                "artifact-export",
                "cas:artifact",
                ContentIdentity.parse_uri("sha256:" + "9" * 64),
            )
            if action is LifecycleDispatchAction.RUN
            else None
        )
        return ExecutionDispatchRequest(
            action,
            "component://fixture/app",
            "components/app",
            worker.target_profile,
            (),
            worker.identity,
            worker.requirements,
            (),
            (),
            digest,
            digest,
            digest,
            digest,
            digest,
            digest,
            digest,
            artifact,
            timeout_seconds,
        )

    def make_result(
        self,
        worker: ExecutionWorker,
        request: ExecutionDispatchRequest,
        *,
        status: DispatchResultStatus = DispatchResultStatus.PASSED,
        exit_status: int = 0,
        stdout: str = "hello from app\n",
        stderr: str = "",
        with_receipt: bool = True,
    ) -> ExecutionDispatchResult:
        digest = ContentIdentity.parse_uri("sha256:" + "1" * 64)
        environment = ObservedExecutionEnvironment(
            "linux",
            "fixture",
            "x86_64",
            1,
            1024,
            toolchain_identities=(request.toolchain_identity,),
        )
        failure = (
            None
            if status is DispatchResultStatus.PASSED
            else RemoteFailureDiagnostic("run.failed", "application exited nonzero")
        )
        manifest = RemoteLifecycleEvidenceManifest(
            request.identity,
            request.authority_identity,
            worker.identity,
            ContentIdentity.parse_uri("sha256:" + "2" * 64),
            request.source_identity,
            request.specification_identity,
            request.flavor_identity,
            request.toolchain_identity,
            request.source_index_identity,
            request.model_scope_identity,
            request.action.value,
            status.value,
            digest,
            canonical_identity(environment.to_dict()),
            digest,
            False,
            (),
            (),
            failure,
            "0" * 32,
        )
        bundle_id = ContentIdentity.parse_uri("sha256:" + "3" * 64)
        receipt = (
            RemoteEvidenceCustodyReceipt(
                request.identity,
                worker.identity,
                manifest.identity,
                bundle_id,
                ContentIdentity.parse_uri("sha256:" + "4" * 64),
                (),
                digest,
                ContentIdentity.parse_uri("sha256:" + "5" * 64),
            )
            if with_receipt
            else None
        )
        return ExecutionDispatchResult(
            request.identity,
            worker.identity,
            None,
            status,
            environment,
            exit_status,
            request.artifact_reference
            or ContentReference("artifact-export", "cas:artifact", digest),
            digest,
            stdout=stdout,
            stderr=stderr,
            evidence_manifest=manifest,
            evidence_reference=ContentReference(
                "remote-lifecycle-evidence",
                "staged:remote-evidence.tar.gz",
                bundle_id,
            ),
            custody_receipt=receipt,
        )

    def test_opt_in_run_releases_after_custody_and_diagnostics_preserving_result(
        self,
    ) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)
        events: list[str] = []

        def execute(*_args, **_kwargs):
            events.append("execute")
            return expected

        def before_release(observed_result):
            events.append("diagnostics")
            self.assertEqual(observed_result, expected)
            # Worker is already unregistered and release intent is durably saved
            # BEFORE diagnostics complete and BEFORE provider release runs.
            self.assertEqual(read_registry(self.catalog).workers, ())
            saved = self.record()
            self.assertEqual(saved["status"], "releasing")
            self.assertEqual(saved["dispatch"]["state"], "complete")
            self.assertEqual(
                saved["dispatch"]["custody_receipt_identity"],
                expected.custody_receipt.identity.uri,
            )
            self.assertEqual(
                saved["dispatch"]["terminal_outcome"]["result_identity"],
                expected.identity.uri,
            )
            self.assertFalse((self.root / "released").exists())

        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=execute),
            environment=self.env,
        )
        result = dispatcher.dispatch(
            worker,
            request,
            cwd=self.root,
            release_after_run=True,
            before_release=before_release,
        )
        self.assertEqual(result, expected)
        self.assertEqual(events, ["execute", "diagnostics"])
        self.assertTrue((self.root / "released").exists())
        final = self.record()
        self.assertEqual(final["status"], "released")
        self.assertEqual(final["dispatch"]["state"], "released")
        self.assertEqual(
            final["dispatch"]["custody_receipt_identity"],
            expected.custody_receipt.identity.uri,
        )
        self.assertEqual(final["dispatch"]["terminal_outcome"]["status"], "passed")
        self.assertEqual(read_registry(self.catalog).workers, ())

    def test_default_run_does_not_release_managed_worker(self) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)
        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=lambda *_a, **_k: expected),
            environment=self.env,
        )
        result = dispatcher.dispatch(worker, request, cwd=self.root)
        self.assertEqual(result, expected)
        self.assertFalse((self.root / "released").exists())
        self.assertEqual(self.record()["status"], "registered")
        self.assertEqual(len(read_registry(self.catalog).workers), 1)

    def test_refuses_non_run_static_and_local_combinations_before_work(self) -> None:
        managed = self.launch()
        executed = []

        def fail_if_called(*_args, **_kwargs):
            executed.append(True)
            raise AssertionError("handler must not execute on refused release opt-in")

        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=fail_if_called),
            environment=self.env,
        )
        for action in (LifecycleDispatchAction.BUILD, LifecycleDispatchAction.TEST):
            with self.subTest(action=action):
                req = self.make_request(managed, action=action)
                with self.assertRaises(ExecutionDispatchAdapterError) as err:
                    dispatcher.dispatch(
                        managed, req, cwd=self.root, release_after_run=True
                    )
                self.assertEqual(err.exception.code, "execution.release_requires_run")

        static_ssh = ExecutionWorker(
            "static-ssh",
            ExecutionWorkerKind.SSH,
            endpoint="user@example.invalid",
            workspace="~/litai",
        )
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(
                static_ssh,
                self.make_request(static_ssh),
                cwd=self.root,
                release_after_run=True,
            )
        self.assertEqual(err.exception.code, "execution.release_requires_managed_ssh")

        local_worker = ExecutionWorker("local", ExecutionWorkerKind.LOCAL)
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(
                local_worker,
                self.make_request(local_worker),
                cwd=self.root,
                release_after_run=True,
            )
        self.assertEqual(err.exception.code, "execution.worker_kind_invalid")

        self.assertEqual(executed, [])
        # Zero manage calls were triggered for the refused dispatches.
        self.assertEqual([call[0] for call in self.calls()], ["allocate"])

    def test_preserves_failed_application_outcome_and_still_releases(self) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        failed = self.make_result(
            worker,
            request,
            status=DispatchResultStatus.FAILED,
            exit_status=7,
            stdout="partial\n",
            stderr="boom\n",
        )
        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=lambda *_a, **_k: failed),
            environment=self.env,
        )
        result = dispatcher.dispatch(
            worker, request, cwd=self.root, release_after_run=True
        )
        self.assertEqual(result, failed)
        self.assertEqual(result.status, DispatchResultStatus.FAILED)
        self.assertEqual(result.exit_status, 7)
        final = self.record()
        self.assertEqual(final["status"], "released")
        self.assertEqual(final["dispatch"]["terminal_outcome"]["status"], "failed")
        self.assertEqual(final["dispatch"]["terminal_outcome"]["exit_status"], 7)
        self.assertEqual(
            final["dispatch"]["terminal_outcome"]["custody_receipt_identity"],
            failed.custody_receipt.identity.uri,
        )

    def test_lost_release_reply_retains_custody_and_recovers_with_allocation_disabled(
        self,
    ) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)
        runs = []

        def execute(*_args, **_kwargs):
            runs.append(True)
            self.mode.write_text("lost-release", encoding="utf-8")
            return expected

        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=execute),
            environment=self.env,
        )
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(worker, request, cwd=self.root, release_after_run=True)
        self.assertEqual(err.exception.code, "worker.provisioner_command_failed")
        saved = self.record()
        self.assertEqual(saved["status"], "releasing")
        self.assertEqual(saved["dispatch"]["state"], "complete")
        self.assertEqual(
            saved["dispatch"]["custody_receipt_identity"],
            expected.custody_receipt.identity.uri,
        )
        self.assertEqual(
            saved["dispatch"]["terminal_outcome"]["result_identity"],
            expected.identity.uri,
        )
        saved_nonce = saved["management"]["release_request"]["nonce"]

        # Disable allocation; explicit release recovery must work with the EXACT
        # same idempotency key and never rerun the application.
        provisioner.configure(self.config, enabled=False)
        self.mode.write_text("ok", encoding="utf-8")
        recovered = leases.manage_lease(
            self.config,
            self.state,
            "lease-worker",
            self.env,
            operation="release",
        )
        self.assertEqual(recovered["status"], "released")
        self.assertEqual(recovered["dispatch"]["state"], "released")
        self.assertEqual(
            recovered["management"]["release_request"]["nonce"], saved_nonce
        )
        self.assertEqual(
            recovered["dispatch"]["terminal_outcome"]["result_identity"],
            expected.identity.uri,
        )
        self.assertEqual(len(runs), 1)
        released_keys = json.loads((self.root / "released").read_text(encoding="utf-8"))
        self.assertEqual(len(released_keys), 1)

    def test_pending_release_reply_retains_uncertainty_and_recovers_idempotently(
        self,
    ) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)

        def execute(*_args, **_kwargs):
            self.mode.write_text("pending", encoding="utf-8")
            return expected

        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=execute),
            environment=self.env,
        )
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(worker, request, cwd=self.root, release_after_run=True)
        self.assertEqual(err.exception.code, "worker.provisioner_release_incomplete")
        saved = self.record()
        self.assertEqual(saved["status"], "releasing")
        saved_nonce = saved["management"]["release_request"]["nonce"]

        self.mode.write_text("ok", encoding="utf-8")
        recovered = leases.manage_lease(
            self.config,
            self.state,
            "lease-worker",
            self.env,
            operation="release",
        )
        self.assertEqual(recovered["status"], "released")
        self.assertEqual(
            recovered["management"]["release_request"]["nonce"], saved_nonce
        )

    def test_durable_write_failure_retains_uncertainty_and_does_not_release(
        self,
    ) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)
        real_write = lease_dispatch.write_private
        call_count = 0

        def fail_on_commit(path, record, *, limit):
            nonlocal call_count
            call_count += 1
            # First write in worker_lease_dispatch marks dispatch="active";
            # second write is the atomic complete+releasing commit.
            if call_count == 2:
                raise OSError("simulated disk write failure")
            return real_write(path, record, limit=limit)

        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=lambda *_a, **_k: expected),
            environment=self.env,
        )
        with patch.object(lease_dispatch, "write_private", side_effect=fail_on_commit):
            with self.assertRaises(OSError):
                dispatcher.dispatch(
                    worker, request, cwd=self.root, release_after_run=True
                )
        self.assertFalse((self.root / "released").exists())
        saved = self.record()
        self.assertEqual(saved["status"], "registered")
        self.assertEqual(saved["dispatch"]["state"], "active")

    def test_missing_custody_receipt_blocks_terminal_release(self) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        unverified = self.make_result(worker, request, with_receipt=False)
        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=lambda *_a, **_k: unverified),
            environment=self.env,
        )
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(worker, request, cwd=self.root, release_after_run=True)
        self.assertEqual(
            err.exception.code, "execution.managed_custody_receipt_missing"
        )
        self.assertFalse((self.root / "released").exists())
        self.assertEqual(self.record()["dispatch"]["state"], "uncertain")

    def test_fenced_attempt_rejects_later_attempt_before_terminal_release(self) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)
        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=lambda *_a, **_k: expected),
            environment=self.env,
        )

        def hijack_attempt(_result):
            path = self.state / "lease-worker.json"
            record = provisioner.read_record(path)
            record["dispatch"]["attempt"] = "f" * 64
            provisioner.write_private(path, record, limit=3 * provisioner.LIMIT)

        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(
                worker,
                request,
                cwd=self.root,
                release_after_run=True,
                before_release=hijack_attempt,
            )
        self.assertEqual(err.exception.code, "worker.provisioner_dispatch_changed")
        self.assertFalse((self.root / "released").exists())

    def test_concurrent_cancellation_invalidates_terminal_release(self) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)

        def execute_with_cancel(*_args, **_kwargs):
            active = self.record()["dispatch"]["attempt"]
            leases.manage_lease(
                self.config,
                self.state,
                "lease-worker",
                self.env,
                operation="release",
                cancel_attempt=active,
            )
            return expected

        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=execute_with_cancel),
            environment=self.env,
        )
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(worker, request, cwd=self.root, release_after_run=True)
        self.assertEqual(err.exception.code, "worker.provisioner_dispatch_cancelled")

    def test_single_opt_in_deadline_bounds_observation_lock_and_terminal_release(
        self,
    ) -> None:
        worker = self.launch()
        request = self.make_request(worker, action=LifecycleDispatchAction.RUN)
        expected = self.make_result(worker, request)
        dispatcher = SshExecutionDispatcher(
            SimpleNamespace(execute=lambda *_a, **_k: expected),
            environment=self.env,
        )
        # Already-expired deadline refuses before work.
        with self.assertRaises(ExecutionDispatchAdapterError) as err:
            dispatcher.dispatch(
                worker,
                request,
                cwd=self.root,
                release_after_run=True,
                release_deadline_monotonic=time.monotonic() - 1.0,
            )
        self.assertEqual(err.exception.code, "worker.provisioner_deadline_exceeded")
        self.assertEqual([call[0] for call in self.calls()], ["allocate"])

        # Deadline consumed by diagnostics before terminal release retains
        # durable release intent & custody for explicit recovery.
        real_monotonic = time.monotonic
        offset = 0.0

        def fake_monotonic() -> float:
            return real_monotonic() + offset

        def exhaust_deadline(_result) -> None:
            nonlocal offset
            offset = 60.0

        with patch("time.monotonic", side_effect=fake_monotonic):
            deadline = fake_monotonic() + 30.0
            with self.assertRaises(ExecutionDispatchAdapterError) as err:
                dispatcher.dispatch(
                    worker,
                    request,
                    cwd=self.root,
                    release_after_run=True,
                    release_deadline_monotonic=deadline,
                    before_release=exhaust_deadline,
                )
        self.assertEqual(err.exception.code, "worker.provisioner_deadline_exceeded")
        saved = self.record()
        self.assertEqual(saved["status"], "releasing")
        self.assertEqual(saved["dispatch"]["state"], "complete")
        self.assertEqual(
            saved["dispatch"]["terminal_outcome"]["result_identity"],
            expected.identity.uri,
        )
        self.assertFalse((self.root / "released").exists())

        # Contended lock respects deadline cleanly.
        lock_path = (self.state / "lease-worker.json").with_suffix(".lock")
        with exclusive_cache_lock(lock_path):
            with self.assertRaises(ExecutionDispatchAdapterError) as lock_err:
                leases.manage_lease(
                    self.config,
                    self.state,
                    "lease-worker",
                    self.env,
                    operation="release",
                    deadline_monotonic=time.monotonic() + 0.05,
                )
            self.assertEqual(
                lock_err.exception.code, "worker.provisioner_deadline_exceeded"
            )

        # Explicit recovery succeeds cleanly afterward.
        recovered = leases.manage_lease(
            self.config,
            self.state,
            "lease-worker",
            self.env,
            operation="release",
        )
        self.assertEqual(recovered["status"], "released")

    def test_cli_release_worker_flag_is_run_only_and_refuses_non_managed_worker(
        self,
    ) -> None:
        from literate_ai.cli.dispatch import CliFailure, _parser

        parser = _parser()
        parsed_run = parser.parse_args(["run", "--release-worker"])
        self.assertTrue(parsed_run.release_worker)
        parsed_default = parser.parse_args(["run"])
        self.assertFalse(parsed_default.release_worker)
        for subcommand in ("build", "test"):
            with self.subTest(subcommand=subcommand):
                with self.assertRaises((CliFailure, SystemExit)):
                    parser.parse_args([subcommand, "--release-worker"])


if __name__ == "__main__":
    unittest.main()
