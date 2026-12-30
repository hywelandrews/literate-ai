"""Consolidated LINK action record, result, proof, dispatch, closure, and receiver.

All 25 behavioral assertions across the LINK action boundary share a single
immutable accepted-artifact fixture built once per module, while each test
isolates its own destination CAS, receiver job directory, and mutable record
dictionary.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import tests.support.fixtures_test_action_accept_result as accept_fixture_module
from literate_ai.adapters.action_dispatch_wire import (
    ActionDispatchDeadline,
    ActionWireError,
    decode_action_response,
    encode_action_request,
    record_identity,
)
from literate_ai.adapters.action_link import execute_link_action
from literate_ai.adapters.action_link_dependencies import reopen_link_result_closure
from literate_ai.adapters.action_link_proof import reopen_link_component
from literate_ai.adapters.action_link_record import LinkWorkerInput
from literate_ai.adapters.action_link_result import LinkWorkerResult
from literate_ai.adapters.qualification_capture import QualificationCaptureError
from literate_ai.application.action_dag_planning import (
    lifecycle_action_id,
    lifecycle_action_payload,
    plan_lifecycle_action_dag,
)
from literate_ai.application.action_dag_scheduler import (
    LifecycleActionDispatchRequest,
    LifecycleActionKind,
    LifecycleActionWorker,
)
from literate_ai.contracts import canonical_identity, canonical_json_bytes
from literate_ai.storage import FileSystemCAS, StorageError
from tests.support.fixtures_test_action_blob_source import blob_path, source_cas_server

_SHARED_ACCEPT_FIXTURE: accept_fixture_module.AcceptWorkerResultTests | None = None


def setUpModule() -> None:
    global _SHARED_ACCEPT_FIXTURE
    fixture = accept_fixture_module.AcceptWorkerResultTests("runTest")
    fixture.setUp()
    _SHARED_ACCEPT_FIXTURE = fixture


def tearDownModule() -> None:
    global _SHARED_ACCEPT_FIXTURE
    if _SHARED_ACCEPT_FIXTURE is not None:
        _SHARED_ACCEPT_FIXTURE.doCleanups()
        _SHARED_ACCEPT_FIXTURE = None


def _shared_accept() -> accept_fixture_module.AcceptWorkerResultTests:
    if _SHARED_ACCEPT_FIXTURE is None:
        setUpModule()
    assert _SHARED_ACCEPT_FIXTURE is not None
    return _SHARED_ACCEPT_FIXTURE


class LinkWorkerInputTests(unittest.TestCase):
    def setUp(self):
        self.fixture = _shared_accept()
        self.deadline = self.fixture.worker.deadline
        self.value = LinkWorkerInput(self.fixture.value, self.fixture.result)

    def admit(self, raw=None):
        raw = self.value.to_bytes() if raw is None else raw
        return LinkWorkerInput.admit(raw, record_identity(raw), self.deadline)

    def test_exact_acceptance_reopens_manifest_without_project_wide_barrier(self):
        admitted = self.admit()
        self.assertEqual(admitted, self.value)
        self.assertEqual(
            admitted.manifest.exports, self.fixture.result.evidence.build.exports
        )
        self.assertEqual(admitted.dependency_links, ())

    def test_foreign_acceptance_input_cannot_be_rehashed_into_link_input(self):
        changed = replace(
            self.value,
            acceptance_result=replace(
                self.value.acceptance_result,
                input_identity=canonical_identity("foreign"),
            ),
        )
        with self.assertRaises(ActionWireError):
            self.admit(changed.to_bytes())

    def test_extra_dependency_cannot_create_project_wide_wait(self):
        changed = replace(
            self.value,
            dependency_links=(("unrelated-link", canonical_identity("result")),),
        )
        with self.assertRaises(ActionWireError):
            self.admit(changed.to_bytes())

    def test_closed_canonical_envelope_and_hash(self):
        raw = self.value.to_bytes()
        for changed in (
            raw + b"\n",
            b"[]",
            canonical_json_bytes(json.loads(raw) | {"policy": "skip"}),
        ):
            with self.subTest(raw=changed[:20]), self.assertRaises(ActionWireError):
                self.admit(changed)
        with self.assertRaises(ActionWireError):
            LinkWorkerInput.admit(raw, canonical_identity("foreign"), self.deadline)


class LinkWorkerResultTests(unittest.TestCase):
    def setUp(self):
        accept = _shared_accept()
        self.deadline = accept.worker.deadline
        self.value = LinkWorkerInput(accept.value, accept.result)
        self.raw = self.value.to_bytes()
        self.identity = record_identity(self.raw)
        self.result = LinkWorkerResult.expected(self.raw, self.identity, self.deadline)

    def admit(self, raw=None, deadline=None):
        raw = self.result.to_bytes() if raw is None else raw
        return LinkWorkerResult.admit(
            raw,
            record_identity(raw),
            input_record=self.raw,
            input_identity=self.identity,
            deadline=deadline or self.deadline,
        )

    def test_exact_manifest_and_acceptance_result_roundtrip(self):
        self.assertEqual(self.admit(), self.result)
        self.assertEqual(self.result.manifest, self.value.manifest)
        self.assertEqual(
            self.result.acceptance_result_identity,
            record_identity(self.value.acceptance_result.to_bytes()),
        )

    def test_rehashed_origin_or_dependency_substitution_refuses(self):
        for changed in (
            replace(self.result, input_identity=canonical_identity("other-input")),
            replace(
                self.result,
                acceptance_result_identity=canonical_identity("other-acceptance"),
            ),
            replace(
                self.result,
                dependency_links=(("other-link", canonical_identity("other-result")),),
            ),
        ):
            with (
                self.subTest(changed=changed.input_identity),
                self.assertRaises(ActionWireError),
            ):
                self.admit(changed.to_bytes())

    def test_rehashed_manifest_change_and_unknown_fields_refuse(self):
        original = json.loads(self.result.to_bytes())
        changed = json.loads(self.result.to_bytes())
        changed["manifest"]["component_revision"] = canonical_identity(
            "foreign"
        ).to_dict()
        for doc in (changed, original | {"skip_verification": True}):
            with self.assertRaises(ActionWireError):
                self.admit(canonical_json_bytes(doc))
        with self.assertRaises(ActionWireError):
            self.admit(self.result.to_bytes() + b"\n")

    def test_expired_result_refuses(self):
        expired = ActionDispatchDeadline(datetime.now(UTC) - timedelta(seconds=1))
        with self.assertRaises(ActionWireError):
            self.admit(deadline=expired)


class LinkComponentProofTests(unittest.TestCase):
    def setUp(self):
        accept = _shared_accept()
        self.deadline = accept.worker.deadline
        self.value = LinkWorkerInput(accept.value, accept.result)
        self.source = accept.worker.cas
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cas = FileSystemCAS(Path(temporary.name) / "link-cas")

    def reopen(self, value=None, **changes):
        raw = (value or self.value).to_bytes()
        arguments = dict(
            input_record=raw,
            input_identity=record_identity(raw),
            cas=self.cas,
            deadline=self.deadline,
            admission_guard=lambda: None,
            blob_source=self.source.get_bytes,
        )
        arguments.update(changes)
        return reopen_link_component(**arguments)

    def test_reopens_accepted_proof_and_archive_from_separate_cas(self):
        manifest, files, reader = self.reopen()
        self.assertEqual(manifest, self.value.manifest)
        self.assertTrue(files)
        self.assertEqual(
            reader.read_json(self.value.acceptance_result.evidence.identity),
            self.value.acceptance_result.evidence.to_dict(),
        )

    def test_missing_supporting_record_refuses_hash_valid_descriptor(self):
        result = self.value.acceptance_result
        omitted = result.evidence.build.source_sbom.bom_identity.uri
        refs = tuple(ref for ref in result.evidence_records if ref.identity != omitted)
        self.assertLess(len(refs), len(result.evidence_records))
        changed = replace(
            self.value, acceptance_result=replace(result, evidence_records=refs)
        )
        with self.assertRaises((QualificationCaptureError, ActionWireError)):
            self.reopen(changed)

    def test_corrupt_archive_refuses_even_when_acceptance_records_are_valid(self):
        archive = (
            self.value.acceptance_input.execution_input.build_result.artifact_archive
        )

        def fetch(ref):
            return b"corrupt" if ref == archive else self.source.get_bytes(ref)

        with self.assertRaises((ActionWireError, StorageError)):
            self.reopen(blob_source=fetch)

    def test_authority_loss_during_transfer_refuses(self):
        healthy = True

        def guard():
            if not healthy:
                raise RuntimeError("authority lost")

        def fetch(ref):
            nonlocal healthy
            healthy = False
            return self.source.get_bytes(ref)

        with self.assertRaisesRegex(RuntimeError, "authority lost"):
            self.reopen(admission_guard=guard, blob_source=fetch)


def _build_link_action_state(test_case: unittest.TestCase):
    accept = _shared_accept()
    deadline = accept.worker.deadline
    value = LinkWorkerInput(accept.value, accept.result)
    build = value.build
    worker = LifecycleActionWorker(
        "link",
        canonical_identity("worker"),
        canonical_identity("catalog"),
        canonical_identity("observed"),
    )
    action = next(
        node
        for node in plan_lifecycle_action_dag(
            build.execution_plan, worker_ids=(worker.worker_id,)
        )
        if node.kind is LifecycleActionKind.LINK
        and node.component_revision == build.plan.component_revision
    )
    payload = canonical_json_bytes(
        lifecycle_action_payload(
            build.execution_plan_identity,
            action.component_revision,
            LifecycleActionKind.LINK,
            build.generation_plan_identity,
        )
    )
    raw = value.to_bytes()
    accepted = value.acceptance_result.to_bytes()
    request = LifecycleActionDispatchRequest(
        canonical_identity("schedule"),
        action,
        worker,
        0,
        (record_identity(accepted),),
        deadline.identity,
        (record_identity(raw),),
    )
    records = {record_identity(item): item for item in (raw, payload, accepted)}
    temporary = tempfile.TemporaryDirectory()
    test_case.addCleanup(temporary.cleanup)
    temp_root = Path(temporary.name).resolve()
    cas = FileSystemCAS(temp_root / "link-action-cas")
    return deadline, value, raw, request, records, accept.worker.cas, cas, temp_root


class LinkActionTests(unittest.TestCase):
    def setUp(self):
        (
            self.deadline,
            self.value,
            self.raw,
            self.request,
            self.records,
            self.source,
            self.cas,
            _temp_root,
        ) = _build_link_action_state(self)

    def execute(self, **changes):
        arguments = dict(
            request=self.request,
            deadline=self.deadline,
            records=self.records,
            expected_worker_identity=self.request.worker.worker_identity,
            cas=self.cas,
            admission_guard=lambda: None,
            blob_source=self.source.get_bytes,
        )
        arguments.update(changes)
        return execute_link_action(**arguments)

    def test_actual_proof_reopening_returns_exact_result(self):
        raw = self.execute()
        result = LinkWorkerResult.admit(
            raw,
            record_identity(raw),
            input_record=self.raw,
            input_identity=record_identity(self.raw),
            deadline=self.deadline,
        )
        self.assertEqual(result.manifest, self.value.manifest)

    def test_wrong_worker_deadline_and_dag_refuse_before_transfer(self):
        action = self.request.action
        for changes in (
            {"expected_worker_identity": canonical_identity("other")},
            {
                "request": replace(
                    self.request, deadline_identity=canonical_identity("other")
                )
            },
            {
                "request": replace(
                    self.request, action=replace(action, predecessor_ids=("other",))
                )
            },
            {
                "request": replace(
                    self.request,
                    action=replace(action, kind=LifecycleActionKind.PACKAGE),
                )
            },
            {
                "request": replace(
                    self.request, action=replace(action, action_id="other")
                )
            },
        ):
            fetch = Mock(side_effect=AssertionError("transfer before admission"))
            with self.subTest(changes=changes), self.assertRaises(ActionWireError):
                self.execute(blob_source=fetch, **changes)
            fetch.assert_not_called()

    def test_predecessor_substitution_refuses(self):
        foreign = b"foreign"
        foreign_id = record_identity(foreign)
        request = replace(self.request, predecessor_result_identities=(foreign_id,))
        records = dict(self.records)
        records.pop(self.request.predecessor_result_identities[0])
        records[foreign_id] = foreign
        with self.assertRaises(ActionWireError):
            self.execute(request=request, records=records)

    def test_cancelled_action_does_not_transfer(self):
        fetch = Mock(side_effect=AssertionError("cancelled transfer"))
        with self.assertRaises(ActionWireError):
            self.execute(cancelled=lambda: True, blob_source=fetch)
        fetch.assert_not_called()

    def test_valid_descriptor_with_corrupt_proof_cannot_return_result(self):
        with self.assertRaises(ActionWireError):
            self.execute(blob_source=lambda _: b"corrupt")


class LinkDependencyTests(unittest.TestCase):
    def setUp(self):
        accept = _shared_accept()
        self.deadline = accept.worker.deadline
        self.value = LinkWorkerInput(accept.value, accept.result)
        self.raw = self.value.to_bytes()
        self.identity = record_identity(self.raw)
        self.result = LinkWorkerResult.expected(self.raw, self.identity, self.deadline)
        self.result_raw = self.result.to_bytes()
        self.result_id = record_identity(self.result_raw)
        self.action = lifecycle_action_id(
            self.value.build.plan.component_revision, LifecycleActionKind.LINK
        )
        self.records = {self.identity: self.raw, self.result_id: self.result_raw}
        self.source = accept.worker.cas
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cas = FileSystemCAS(Path(temporary.name) / "link-closure")

    def reopen(self, **changes):
        arguments = dict(
            roots=((self.action, self.result_id),),
            execution_plan_identity=self.value.build.execution_plan_identity,
            records=self.records,
            cas=self.cas,
            deadline=self.deadline,
            admission_guard=lambda: None,
            blob_source=self.source.get_bytes,
        )
        arguments.update(changes)
        return reopen_link_result_closure(**arguments)

    def test_complete_leaf_proof_and_shared_reference_are_reopened_once(self):
        fetch = Mock(wraps=self.source.get_bytes)
        result = self.reopen(
            roots=((self.action, self.result_id), (self.action, self.result_id)),
            blob_source=fetch,
        )
        self.assertEqual(result, ((self.value, self.result),))
        self.assertTrue(fetch.called)
        self.assertEqual(
            len(fetch.call_args_list),
            len({call.args[0] for call in fetch.call_args_list}),
        )

    def test_foreign_action_or_execution_plan_refuses_before_blob_fetch(self):
        for changes in (
            {"roots": (("other-link", self.result_id),)},
            {"execution_plan_identity": canonical_identity("other-plan")},
        ):
            fetch = Mock(side_effect=AssertionError("unexpected fetch"))
            with self.assertRaises(ActionWireError):
                self.reopen(blob_source=fetch, **changes)
            fetch.assert_not_called()

    def test_missing_input_and_unrelated_records_refuse_before_fetch(self):
        for records in (
            {self.result_id: self.result_raw},
            self.records | {record_identity(b"extra"): b"extra"},
        ):
            fetch = Mock(side_effect=AssertionError("unexpected fetch"))
            with self.assertRaises(ActionWireError):
                self.reopen(records=records, blob_source=fetch)
            fetch.assert_not_called()

    def test_corrupt_accepted_proof_does_not_return_a_closure(self):
        with self.assertRaises(ActionWireError):
            self.reopen(blob_source=lambda _: b"corrupt")

    def test_leaf_has_no_dependency_records(self):
        self.assertEqual(self.reopen(roots=(), records={}), ())

    def test_transfer_cannot_replace_the_admitted_record_snapshot(self):
        def fetch(ref):
            self.records.clear()
            return self.source.get_bytes(ref)

        self.assertEqual(self.reopen(blob_source=fetch), ((self.value, self.result),))


class LinkReceiverTests(unittest.TestCase):
    def setUp(self):
        (
            self.deadline,
            self.value,
            self.raw,
            self.request,
            self.records,
            self.source,
            self.cas,
            temp_root,
        ) = _build_link_action_state(self)
        self.jobs = temp_root / "link-receiver-jobs"
        self.jobs.mkdir()

    def run_receiver(self, *, cas, url=None, identity=None):
        command = [
            sys.executable,
            "-I",
            "-m",
            "literate_ai.action_worker",
            "--cas",
            str(cas.root),
            "--workspace",
            str(self.jobs),
        ]
        if url is not None:
            command.extend(("--source-cas-url", url, "--allow-http"))
        return subprocess.run(
            command,
            input=encode_action_request(self.request, self.deadline, self.records),
            capture_output=True,
            timeout=30,
            env=dict(
                os.environ,
                LITAI_ACTION_WORKER_IDENTITY=identity
                or self.request.worker.worker_identity.uri,
            ),
        )

    def test_actual_command_transfers_proof_and_returns_verified_link(self):
        refs = (
            *self.value.acceptance_result.evidence_records,
            self.value.acceptance_input.execution_input.build_result.artifact_archive,
        )
        blobs = {blob_path(ref): self.source.get_bytes(ref) for ref in refs}
        with source_cas_server(blobs) as (url, reads):
            process = self.run_receiver(cas=self.cas, url=url)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        outcome, raw = decode_action_response(process.stdout, self.request)
        self.assertIsNone(outcome.failure_code)
        result = LinkWorkerResult.admit(
            raw,
            record_identity(raw),
            input_record=self.raw,
            input_identity=record_identity(self.raw),
            deadline=self.deadline,
        )
        self.assertEqual(result.manifest, self.value.manifest)
        self.assertTrue(reads)
        self.assertEqual(list(self.jobs.iterdir()), [])

    def test_missing_explicit_transport_returns_failure(self):
        process = self.run_receiver(cas=self.cas)
        outcome, raw = decode_action_response(process.stdout, self.request)
        self.assertIsNotNone(outcome.failure_code)
        self.assertIsNone(raw)
        self.assertEqual(list(self.jobs.iterdir()), [])
