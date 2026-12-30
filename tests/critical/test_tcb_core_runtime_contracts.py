"""Fast deterministic unit tests covering TCB and core runtime contracts."""

from __future__ import annotations

import hashlib
import io
import json
import os
import pickle
import tempfile
import threading
import time
import unittest
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from literate_ai.adapters.builders.hex import HexToolchain
from literate_ai.adapters.builders.mix import (
    ElixirToolchain,
    MixToolchain,
)
from literate_ai.adapters.builders.rebar3 import Rebar3Toolchain
from literate_ai.adapters.component_acceptance import ServiceHttpProbe
from literate_ai.adapters.dependencies.python_archive import WheelPayload
from literate_ai.adapters.dependencies.python_install import (
    InstalledPythonWheels,
    _requests,
)
from literate_ai.adapters.dependencies.python_lock import (
    LockedPythonWheel,
    PythonWheelLock,
)
from literate_ai.adapters.dependencies.python_source import PythonSourceAuthority
from literate_ai.adapters.dependencies.python_target import PythonWheelTarget
from literate_ai.adapters.dependencies.types import DependencyObservationError
from literate_ai.adapters.lifecycle import local as local_lifecycle
from literate_ai.adapters.lifecycle.standard_local import (
    LocalStandardLifecycleError,
    PersistentServiceAcceptanceError,
)
from literate_ai.adapters.lifecycle.standard_local_service_acceptance import (
    _StandardLocalServiceAcceptanceMixin,
)
from literate_ai.adapters.lifecycle.standard_mix import (
    StandardMixTarget,
    _MixObserver,
)
from literate_ai.adapters.lifecycle.standard_python import (
    _SCHEMA as PYTHON_DEP_SCHEMA,
)
from literate_ai.adapters.lifecycle.standard_python import (
    StandardPythonBuildBinding,
    StandardPythonTarget,
    _require_dependency_document,
    reopen_standard_python_dependency_records,
)
from literate_ai.adapters.retained_original_unit_evidence import (
    OriginalRetainedUnitEvidence,
)
from literate_ai.adapters.retained_unit_verification import (
    RetainedUnitVerificationSelection,
)
from literate_ai.application.receipt_evidence_matrix import (
    ReceiptEvidenceCell,
    ReceiptEvidenceError,
    ReceiptEvidenceJobRequirement,
    ReceiptEvidenceRun,
    ReceiptEvidenceStepRequirement,
    receipt_evidence_target,
    receipt_evidence_workflow,
)
from literate_ai.application.receipt_evidence_pipeline import (
    PlannedStep,
    ReceiptEvidencePipelineError,
    _frozen,
    _issue_verified_listing,
    _make_commands,
    _pytest_arguments,
    _require_issued_listing,
    artifact_slug,
    bounded_zip_members,
    job_instances,
    matrix_text,
    pytest_collection_member,
    step_digest,
)
from literate_ai.cli.dispatch import CliFailure
from literate_ai.cli.execution_workers import (
    SelectedExecutionWorker,
    _parameter_pairs,
    admit_execution_worker_health,
    dispatch_with_worker_health_poll,
    select_execution_worker,
)
from literate_ai.cli.retained_unit_execution import (
    _CANONICAL_AUTHORITY_PLAN,
    EXECUTION_PLAN_SCHEMA,
    _CanonicalRetainedAuthorityPlan,
    _PreparedRetainedUnitExecution,
    _worker_selection_identity,
)
from literate_ai.cli.retained_unit_verification import (
    receive_selected_unit_packages,
    verification_selection_from_args,
    write_original_verification_evidence,
)
from literate_ai.contracts import (
    BlobRef,
    ContentIdentity,
    StandardPythonWheelCommandProfile,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.execution_dispatch import (
    ExecutionWorker,
    ExecutionWorkerKind,
)
from literate_ai.storage.events import AppendOnlyEventStore


def _cid(label: str) -> ContentIdentity:
    return canonical_identity({"fixture": label})


class RetainedUnitExecutionRuntimeTests(unittest.TestCase):
    def _selected(self, worker_id: str = "w1", params: tuple = ()):
        worker = ExecutionWorker(
            worker_id, ExecutionWorkerKind.LOCAL, target_profile="host"
        )
        return SelectedExecutionWorker(worker, params, _cid("cat"), Path("/tmp/w.json"))

    def test_worker_selection_identity_and_prepared_preview(self) -> None:
        sel_a = self._selected("w1", (("arch", "arm64"),))
        sel_b = self._selected("w1", (("arch", "x86_64"),))
        self.assertEqual(
            _worker_selection_identity(sel_a), _worker_selection_identity(sel_a)
        )
        self.assertNotEqual(
            _worker_selection_identity(sel_a), _worker_selection_identity(sel_b)
        )

        exec_prepared = _PreparedRetainedUnitExecution(
            context=(),
            manifest=SimpleNamespace(),
            selected=sel_a,
            planning=SimpleNamespace(plan=SimpleNamespace(identity=_cid("plan"))),
            specification_context=SimpleNamespace(),
            verification_selection=None,
            request={"operation": "execute"},
            authorization=_cid("auth-exec"),
            original_context=None,
        )
        preview = exec_prepared.preview()
        self.assertEqual(preview["schema"], EXECUTION_PLAN_SCHEMA)
        self.assertFalse(preview["executed"])
        self.assertFalse(preview["release_authorized"])

        verify_prepared = replace(
            exec_prepared, verification_selection=SimpleNamespace()
        )
        self.assertEqual(
            verify_prepared.preview()["schema"],
            "literate-ai/retained-unit-package-verification-plan@1",
        )

    def test_canonical_authority_plan_seal_pid_transport_and_drift(self) -> None:
        sel_a = self._selected("w1")
        sel_b = self._selected("w2")
        plan_a = SimpleNamespace(identity=_cid("plan-a"))
        plan_b = SimpleNamespace(identity=_cid("plan-b"))
        ver_sel = SimpleNamespace(require_current=Mock())
        policy = SimpleNamespace()
        authority_result = [None, sel_a, SimpleNamespace(plan=plan_a)]
        prepared = SimpleNamespace(
            context=(None, None, policy, None, None, None, lambda: authority_result),
            selected=sel_a,
            planning=SimpleNamespace(plan=plan_a),
            verification_selection=ver_sel,
        )

        with self.assertRaisesRegex(TypeError, "private-authority-plan-required"):
            _CanonicalRetainedAuthorityPlan(prepared)

        canonical = _CanonicalRetainedAuthorityPlan(
            prepared, _seal=_CANONICAL_AUTHORITY_PLAN
        )
        with self.assertRaisesRegex(TypeError, "cannot-be-transported"):
            pickle.dumps(canonical)

        self.assertIs(canonical(), plan_a)
        ver_sel.require_current.assert_called_with(policy)
        self.assertIs(canonical._from_receiver_preparation(plan_a), plan_a)

        with self.assertRaisesRegex(ValueError, "execution-authority-changed"):
            canonical._from_receiver_preparation(plan_b)

        authority_result[1] = sel_b
        with self.assertRaisesRegex(ValueError, "execution-worker-selection-changed"):
            canonical()

        receiver_ctx = SimpleNamespace(
            matches_canonical_worker_selection=lambda ident: (
                ident == _worker_selection_identity(sel_a)
            )
        )
        self.assertTrue(canonical._matches_receiver_selection(receiver_ctx))

        object.__setattr__(canonical, "_pid", os.getpid() + 999999)
        with self.assertRaisesRegex(ValueError, "authority-plan-not-original"):
            canonical()


class LocalLifecycleAdaptersRuntimeTests(unittest.TestCase):
    def test_files_and_consumed_files_validation(self) -> None:
        encoded = local_lifecycle._files({"files": {"src/app.py": "print(1)\n"}})
        self.assertEqual(encoded, {"src/app.py": b"print(1)\n"})
        with self.assertRaises(ValueError):
            local_lifecycle._files({})
        with self.assertRaises(TypeError):
            local_lifecycle._files({"files": {"src/app.py": 123}})
        with self.assertRaises(ValueError):
            local_lifecycle._files({"files": {"../escape.py": "bad"}})

        self.assertEqual(
            local_lifecycle._lifecycle_consumed_files(
                {
                    "generated_test_suite_path": "tests/test_gen.py",
                    "source_sbom_path": "sbom/source.json",
                }
            ),
            ("tests/test_gen.py", "sbom/source.json"),
        )
        with self.assertRaisesRegex(ValueError, "invalid"):
            local_lifecycle._lifecycle_consumed_files({"source_sbom_path": 42})
        with self.assertRaisesRegex(ValueError, "unique"):
            local_lifecycle._lifecycle_consumed_files(
                {
                    "generated_test_suite_path": "same.json",
                    "source_sbom_path": "same.json",
                }
            )

    def test_workspace_stale_artifact_cleanup_and_event_store(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            local_lifecycle._materialize_files(
                root, {"src/a.py": b"x = 1\n", "src/b.py": b"y = 2\n"}
            )
            self.assertEqual((root / "src/a.py").read_bytes(), b"x = 1\n")

            sidecar_dir = root / ".codegraph"
            sidecar_dir.mkdir(parents=True)
            (sidecar_dir / "codegraph.db").write_bytes(b"db")
            local_lifecycle._remove_stale_index_sidecar(root)
            self.assertFalse(sidecar_dir.exists())

            sidecar_dir.mkdir(parents=True)
            (sidecar_dir / "unexpected.txt").write_text("bad", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsafe artifacts"):
                local_lifecycle._remove_stale_index_sidecar(root)
            (sidecar_dir / "unexpected.txt").unlink()
            sidecar_dir.rmdir()

            si_dir = root / "litai/source-intelligence"
            si_dir.mkdir(parents=True)
            (si_dir / "stale.json").write_text("{}", encoding="utf-8")
            local_lifecycle._remove_stale_source_intelligence(root, {"src/a.py"})
            self.assertTrue((root / "src/a.py").exists())

            events = local_lifecycle.LifecycleEventStoreAdapter(
                AppendOnlyEventStore(root / "events")
            )
            events.append("run-1", {"event_type": "started", "seq": 1})
            events.append("run-1", {"event_type": "finished", "seq": 2})
            self.assertEqual(len(events.stream("run-1")), 2)


class ExecutionWorkersCliRuntimeTests(unittest.TestCase):
    def _selected(self, *, explicit: bool = True) -> SelectedExecutionWorker:
        worker = ExecutionWorker(
            "worker-1", ExecutionWorkerKind.LOCAL, target_profile="host"
        )
        return SelectedExecutionWorker(
            worker,
            (("os", "linux"),),
            _cid("catalog"),
            Path("/tmp/workers.json") if explicit else None,
        )

    def test_parameter_pairs_and_implicit_local_selection(self) -> None:
        self.assertEqual(_parameter_pairs(("b=2", "a=1")), (("a", "1"), ("b", "2")))
        for bad in (("noequals",), ("=empty",), ("empty=",), (123,)):
            with self.assertRaises(CliFailure) as ctx:
                _parameter_pairs(bad)
            self.assertEqual(ctx.exception.code, "execution.worker_parameter_invalid")

        local = select_execution_worker(
            SimpleNamespace(worker=None, worker_param=()),
            project_root=Path("/tmp"),
            target_profile="host",
        )
        self.assertTrue(local.implicit_local)
        self.assertEqual(local.worker.worker_id, "local")

        with self.assertRaises(CliFailure) as ctx:
            select_execution_worker(
                SimpleNamespace(worker=None, worker_param=("a=1",)),
                project_root=Path("/tmp"),
                target_profile="host",
            )
        self.assertEqual(ctx.exception.code, "execution.worker_required")

    def test_admit_worker_health_and_poll_dispatch(self) -> None:
        job_id = _cid("job")
        explicit = self._selected(explicit=True)
        implicit = self._selected(explicit=False)

        self.assertIsNone(
            admit_execution_worker_health(
                SimpleNamespace(worker_health_config=None), explicit, job_id
            )
        )
        with self.assertRaises(CliFailure) as ctx:
            admit_execution_worker_health(
                SimpleNamespace(worker_health_config="/tmp/health.json"),
                implicit,
                job_id,
            )
        self.assertEqual(ctx.exception.code, "execution.worker_health_catalog_required")

        fake_inputs = SimpleNamespace(policy=SimpleNamespace(maximum_retries=1))
        attempts: list[int] = []

        def flaky_inspector(_inputs, *, job_identity, attempt):
            attempts.append(attempt)
            if attempt == 0:
                return (
                    {"assessment": {"health": "degraded", "decision": "retry"}},
                    2,
                )
            return ({"assessment": {"health": "healthy", "decision": "admit"}}, 0)

        res = admit_execution_worker_health(
            SimpleNamespace(worker_health_config="/tmp/h.json"),
            explicit,
            job_id,
            loader=lambda *_a, **_k: fake_inputs,
            inspector=flaky_inspector,
        )
        self.assertEqual(attempts, [0, 1])
        self.assertEqual(res["assessment"]["health"], "healthy")

        def hold_inspector(_inputs, *, job_identity, attempt):
            return ({"assessment": {"health": "unhealthy", "decision": "hold"}}, 1)

        with self.assertRaises(CliFailure) as ctx:
            admit_execution_worker_health(
                SimpleNamespace(worker_health_config="/tmp/h.json"),
                explicit,
                job_id,
                loader=lambda *_a, **_k: fake_inputs,
                inspector=hold_inspector,
            )
        self.assertEqual(ctx.exception.code, "execution.worker_health_hold")

        active = admit_execution_worker_health(
            SimpleNamespace(worker_health_config="/tmp/h.json"),
            explicit,
            job_id,
            loader=lambda *_a, **_k: fake_inputs,
            inspector=hold_inspector,
            active_job=True,
        )
        self.assertIn("continue-current-job", active["active_job_impact"])

        with self.assertRaises(CliFailure) as ctx:
            admit_execution_worker_health(
                SimpleNamespace(worker_health_config="/tmp/h.json"),
                explicit,
                job_id,
                loader=lambda *_a, **_k: (_ for _ in ()).throw(ValueError("bad")),
                inspector=hold_inspector,
            )
        self.assertEqual(ctx.exception.code, "execution.worker_health_invalid")

        # Direct dispatch without health config returns empty polls.
        value, polls = dispatch_with_worker_health_poll(
            SimpleNamespace(worker_health_config=None),
            explicit,
            job_id,
            lambda: "done",
        )
        self.assertEqual((value, polls), ("done", ()))

        # Active poll captures poll errors without aborting in-flight dispatch.
        gate = threading.Event()

        def slow_dispatch():
            gate.wait(2.0)
            return "completed"

        def failing_admission(*_a, **_k):
            gate.set()
            raise CliFailure("execution.worker_health_hold", "holding new work")

        value2, polls2 = dispatch_with_worker_health_poll(
            SimpleNamespace(
                worker_health_config="/tmp/h.json", worker_health_poll_seconds=0.01
            ),
            explicit,
            job_id,
            slow_dispatch,
            admission=failing_admission,
        )
        self.assertEqual(value2, "completed")
        self.assertTrue(polls2)
        self.assertEqual(polls2[0]["code"], "execution.worker_health_hold")


class PythonWheelInstallRuntimeTests(unittest.TestCase):
    def _make_staged(self, directory: Path, entries: dict[str, bytes]):
        wheel_name = "demo-1.0.0-py3-none-any.whl"
        wheel_path = directory / wheel_name
        with zipfile.ZipFile(wheel_path, "w") as zf:
            for name, content in entries.items():
                zf.writestr(name, content)
        digest = hashlib.sha256(wheel_path.read_bytes()).hexdigest()
        pkg = LockedPythonWheel("demo", "1.0.0", wheel_name, digest, ">=3.11", ())
        lock = PythonWheelLock(
            environment=(("python_version", "3.12"),),
            tags=("py3-none-any",),
            requirements=("demo==1.0.0",),
            packages=(pkg,),
            edges=(),
        )
        return SimpleNamespace(directory=directory, lock=lock)

    def test_requests_entry_point_validation_and_collisions(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            good = self._make_staged(
                root,
                {
                    "demo-1.0.0.dist-info/entry_points.txt": (
                        b"[console_scripts]\ndemo-cli = demo.cli:main\n"
                    )
                },
            )
            reqs = _requests(good)
            self.assertEqual(reqs[0]["console"], {"demo-cli": "demo.cli:main"})

            ambiguous = self._make_staged(
                root,
                {
                    "a.dist-info/entry_points.txt": b"",
                    "b.dist-info/entry_points.txt": b"",
                },
            )
            with self.assertRaisesRegex(DependencyObservationError, "ambiguous"):
                _requests(ambiguous)

            bad_callable = self._make_staged(
                root,
                {
                    "demo-1.0.0.dist-info/entry_points.txt": (
                        b"[console_scripts]\ndemo = not_a_callable\n"
                    )
                },
            )
            with self.assertRaisesRegex(DependencyObservationError, "portable"):
                _requests(bad_callable)

            collision = self._make_staged(
                root,
                {
                    "demo-1.0.0.dist-info/entry_points.txt": (
                        b"[console_scripts]\nsame = demo:a\n"
                        b"[gui_scripts]\nsame = demo:b\n"
                    )
                },
            )
            with self.assertRaisesRegex(DependencyObservationError, "collide"):
                _requests(collision)

    def test_installed_python_wheels_revalidate_detects_target_and_payload_drift(
        self,
    ) -> None:
        target = SimpleNamespace(identity=_cid("target-1"))
        obs = SimpleNamespace(marker="v1")
        installed = InstalledPythonWheels(
            directory=Path("/tmp/inst/root"),
            toolchain=SimpleNamespace(),
            target=target,
            installer_identity=_cid("inst"),
            install_process_identity=_cid("proc"),
            observation=obs,
            package_schemes={},
            changes={},
            staged=SimpleNamespace(),
            environment={},
        )
        with (
            patch(
                "literate_ai.adapters.dependencies.python_install."
                "observe_python_wheel_target",
                return_value=SimpleNamespace(identity=_cid("target-1")),
            ),
            patch(
                "literate_ai.adapters.dependencies.python_install."
                "observe_python_installation",
                return_value=obs,
            ),
        ):
            installed.revalidate()

        with patch(
            "literate_ai.adapters.dependencies.python_install."
            "observe_python_wheel_target",
            return_value=SimpleNamespace(identity=_cid("target-drifted")),
        ):
            with self.assertRaisesRegex(DependencyObservationError, "target changed"):
                installed.revalidate()

        with (
            patch(
                "literate_ai.adapters.dependencies.python_install."
                "observe_python_wheel_target",
                return_value=SimpleNamespace(identity=_cid("target-1")),
            ),
            patch(
                "literate_ai.adapters.dependencies.python_install."
                "observe_python_installation",
                return_value=SimpleNamespace(marker="drifted"),
            ),
        ):
            with self.assertRaisesRegex(DependencyObservationError, "payload changed"):
                installed.revalidate()


class RetainedUnitVerificationRuntimeTests(unittest.TestCase):
    def test_deadline_bounds_selection_type_and_exclusive_evidence_write(
        self,
    ) -> None:
        policy = SimpleNamespace(max_index_bytes=1024)
        for bad_timeout in (0, -5, 3 * 60 * 60 + 1, True, "60"):
            args = SimpleNamespace(verification_timeout_seconds=bad_timeout)
            with self.assertRaisesRegex(
                ValueError, "finite-verification-deadline-required"
            ):
                verification_selection_from_args(args, policy)

        with self.assertRaisesRegex(
            TypeError, "explicit-verification-selection-required"
        ):
            receive_selected_unit_packages(
                object(),
                SimpleNamespace(require_current=lambda: None),
                object_root=Path("/tmp"),
                receiver_context=None,
            )

        unbacked = RetainedUnitVerificationSelection.__new__(
            RetainedUnitVerificationSelection
        )
        object.__setattr__(unbacked, "source", None)
        with self.assertRaisesRegex(ValueError, "private-verification-source-required"):
            receive_selected_unit_packages(
                unbacked,
                SimpleNamespace(require_current=lambda: None),
                object_root=Path("/tmp"),
                receiver_context=None,
            )

        with tempfile.TemporaryDirectory() as raw:
            out = Path(raw).resolve() / "evidence.json"
            with self.assertRaisesRegex(TypeError, "typed-original-evidence-required"):
                write_original_verification_evidence(out, {"not": "typed"})

            blob = BlobRef("a" * 64, 4, media_type="application/json")
            evidence = OriginalRetainedUnitEvidence(
                retained_plan_identity=_cid("plan"),
                worker_identity=_cid("worker"),
                execution_request=blob,
                retained_receipt=blob,
                planning_evidence=blob,
                accepted_run_evidence=blob,
                link_proof=blob,
                result_index=blob,
            )
            write_original_verification_evidence(out, evidence)
            self.assertEqual(
                json.loads(out.read_text(encoding="utf-8")), evidence.to_dict()
            )
            with self.assertRaises(FileExistsError):
                write_original_verification_evidence(out, evidence)


class ReceiptEvidenceMatrixRuntimeTests(unittest.TestCase):
    def test_workflow_target_cell_and_step_requirements(self) -> None:
        wf = receipt_evidence_workflow("owner/repo")
        self.assertEqual(wf, receipt_evidence_workflow("owner/repo"))
        target = receipt_evidence_target("cell", "linux-py312")
        self.assertIsInstance(target, ContentIdentity)
        with self.assertRaises(ValueError):
            receipt_evidence_target("bogus", "x")

        run = ReceiptEvidenceRun("inv-1", "owner/repo", "a" * 40, wf, 10, 20)
        self.assertEqual(run.context(target).target, target)

        cell = ReceiptEvidenceCell(
            "linux-py312",
            {"os": "linux"},
            (("a-check", b"{}"), ("b-check", b"{}")),
        )
        self.assertEqual(cell.name, "linux-py312")
        with self.assertRaises(ReceiptEvidenceError) as ctx:
            ReceiptEvidenceCell("linux", {}, ())
        self.assertEqual(ctx.exception.code, "receipt_evidence.cell_unchecked")
        with self.assertRaises(ReceiptEvidenceError) as ctx:
            ReceiptEvidenceCell("linux", {}, (("b", b"x"), ("a", b"y")))
        self.assertEqual(ctx.exception.code, "receipt_evidence.cell_invalid")
        with self.assertRaises(ReceiptEvidenceError) as ctx:
            ReceiptEvidenceCell("linux", {}, (("a", b""),))
        self.assertEqual(ctx.exception.code, "receipt_evidence.cell_invalid")

        step = ReceiptEvidenceStepRequirement(
            step="python-check",
            invocation=(
                "make python-check PYTHON_TEST_RELEASE_EVIDENCE=1 "
                "PYTHON_TEST_PATTERN=test*.py"
            ),
            suite="python-check",
            start_directory="tests",
            pattern="test*.py",
            authority_identity=_cid("auth"),
            required_passed=("test_smoke",),
        )
        self.assertEqual(step.to_dict()["required_passed"], ["test_smoke"])

        with self.assertRaises(ReceiptEvidenceError):
            ReceiptEvidenceStepRequirement(
                step="python-check",
                invocation="make python-check PYTHON_TEST_PATTERN=test*.py",
                suite="python-check",
                start_directory="tests",
                pattern="test*.py",
                authority_identity=_cid("auth"),
            )
        with self.assertRaises(ReceiptEvidenceError):
            ReceiptEvidenceStepRequirement(
                step="python-check",
                invocation="make python-check --release-evidence",
                suite="python-check",
                start_directory="tests",
                pattern="missing_pattern.py",
                authority_identity=_cid("auth"),
            )

        job_req = ReceiptEvidenceJobRequirement(
            name="linux-py312",
            steps=(step,),
            target="linux-py312",
        )
        self.assertEqual(job_req.to_dict()["name"], "linux-py312")


class ReceiptEvidencePipelineRuntimeTests(unittest.TestCase):
    def test_matrix_substitution_parsing_and_bounded_zip(self) -> None:
        self.assertEqual(
            matrix_text("os=${{ matrix.os }} miss=${{ matrix.nope }}", {"os": "linux"}),
            "os=linux miss=",
        )
        ps = PlannedStep(name="s1", evidence="e1", source="src", pattern="test*.py")
        self.assertEqual(
            ps.to_dict(),
            {
                "name": "s1",
                "evidence": "e1",
                "source": "src",
                "pattern": "test*.py",
                "allow_skipped": False,
            },
        )
        self.assertEqual(len(step_digest({"name": "a"})), 64)
        self.assertEqual(artifact_slug("Checks (linux, 3.12)"), "Checks-linux-3.12")
        self.assertEqual(
            pytest_collection_member("out/junit.xml"),
            "pytest-collections/out__junit.xml.json",
        )

        self.assertEqual(
            _pytest_arguments("pytest -q --junitxml=out.xml tests/a.py"),
            ("-q", "tests/a.py"),
        )
        with self.assertRaises(ReceiptEvidencePipelineError):
            _pytest_arguments("echo hello world")

        self.assertEqual(
            _make_commands("set -euo pipefail\nmake python-check FOO=1\n"),
            [("python-check", ("FOO=1",))],
        )
        self.assertEqual(_make_commands("python3 foo.py"), [])

        with self.assertRaises(ReceiptEvidencePipelineError):
            job_instances({}, (), full_qualification=False)
        wf = {
            "jobs": {
                "checks": {"runs-on": "ubuntu"},
                "macos-qualification": {
                    "runs-on": "macos-15",
                    "strategy": {"matrix": {"include": [{"python": "3.12"}]}},
                },
            }
        }
        self.assertEqual(
            len(job_instances(wf, [{"os": "ubuntu"}], full_qualification=True)), 2
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("a.json", b'{"ok":true}')
            zf.writestr("b.txt", b"hello")
        members = bounded_zip_members(buf.getvalue())
        self.assertEqual(members["b.txt"], b"hello")

        with self.assertRaises(ReceiptEvidencePipelineError) as ctx:
            bounded_zip_members(b"not-a-zip")
        self.assertEqual(ctx.exception.code, "pipeline.archive_invalid")
        with self.assertRaises(ReceiptEvidencePipelineError) as ctx:
            bounded_zip_members(buf.getvalue(), max_members=1)
        self.assertEqual(ctx.exception.code, "pipeline.archive_bounds")
        with self.assertRaises(ReceiptEvidencePipelineError) as ctx:
            bounded_zip_members(buf.getvalue(), max_member_bytes=3)
        self.assertEqual(ctx.exception.code, "pipeline.archive_bounds")

    def test_frozen_and_verified_run_listing_seal(self) -> None:
        frozen = _frozen({"a": [1, {"b": b"xy"}]})
        with self.assertRaises(TypeError):
            frozen["a"] = 2
        with self.assertRaises(TypeError):
            _frozen({"bad": object()})

        listing = _issue_verified_listing(
            repository="owner/repo",
            run_id="123",
            run_attempt="1",
            head_sha="a" * 40,
            workflow_ref="owner/repo/.github/workflows/ci.yml@refs/heads/main",
            workflow_sha="b" * 40,
            started_at=100,
            finished_at=200,
            jobs={"checks": {"status": "completed"}},
            discovery={},
            workspace={"checks": "/work"},
        )
        _require_issued_listing(listing)
        forged = replace(listing, run_id="123")
        with self.assertRaisesRegex(TypeError, "issued listing"):
            _require_issued_listing(forged)


class StandardMixLifecycleRuntimeTests(unittest.TestCase):
    def _hex(self, elixir_version: str = "1.17.3") -> HexToolchain:
        parts = tuple(int(x) for x in elixir_version.split("."))
        elixir_bindings = tuple(
            (
                f"/opt/elixir/{elixir_version}/bin/f{i}",
                _cid(f"elx-{elixir_version}-{i}").uri,
            )
            for i in range(4)
        )
        elixir = ElixirToolchain(
            command=("/usr/bin/elixir",),
            version=elixir_version,
            version_info=parts,
            otp_version="27",
            file_bindings=elixir_bindings,
        )
        mix_bindings = tuple(
            (f"/opt/mix/{elixir_version}/f{i}", _cid(f"mix-{elixir_version}-{i}").uri)
            for i in range(4)
        )
        mix = MixToolchain(
            elixir=elixir,
            version=elixir_version,
            file_bindings=mix_bindings,
        )
        hex_bindings = tuple(
            (f"/opt/hex/ebin/f{i}.beam", _cid(f"hex-{elixir_version}-{i}").uri)
            for i in range(12)
        )
        return HexToolchain(
            mix=mix,
            ebin="/opt/hex/ebin",
            version="2.1.1",
            file_bindings=hex_bindings,
        )

    def test_mix_target_validation_v1_v2_and_observer_guards(self) -> None:
        hex_tc = self._hex("1.17.3")
        t1 = StandardMixTarget(_cid("rev"), _cid("resolver"), hex_tc)
        self.assertEqual(t1.to_dict()["schema"], "literate-ai/standard-mix-target@1")
        self.assertEqual(t1.build_system_toolchain_identity.uri, hex_tc.identity)

        rebar_ok = Rebar3Toolchain(
            elixir=hex_tc.mix.elixir,
            executable="/usr/bin/rebar3",
            escript="/usr/bin/escript",
            version="3.24.0",
            file_bindings=(
                ("/usr/bin/rebar3", _cid("r1").uri),
                ("/usr/bin/escript", _cid("r2").uri),
            ),
        )
        t2 = StandardMixTarget(_cid("rev"), _cid("resolver"), hex_tc, rebar_ok)
        self.assertEqual(t2.to_dict()["schema"], "literate-ai/standard-mix-target@2")
        self.assertNotEqual(t1.identity, t2.identity)

        other_hex = self._hex("1.18.0")
        rebar_mismatch = Rebar3Toolchain(
            elixir=other_hex.mix.elixir,
            executable="/usr/bin/rebar3",
            escript="/usr/bin/escript",
            version="3.24.0",
            file_bindings=(
                ("/usr/bin/rebar3", _cid("r3").uri),
                ("/usr/bin/escript", _cid("r4").uri),
            ),
        )
        with self.assertRaisesRegex(ValueError, "Rebar3 differs"):
            StandardMixTarget(_cid("rev"), _cid("resolver"), hex_tc, rebar_mismatch)
        with self.assertRaises(TypeError):
            StandardMixTarget("not-cid", _cid("resolver"), hex_tc)

        guard_calls: list[str] = []
        observer = _MixObserver(
            source=SimpleNamespace(),
            artifact=SimpleNamespace(),
            target=t1,
            history_verifier=lambda _x: None,
            authority_guard=lambda: guard_calls.append("checked"),
        )
        with patch(
            "literate_ai.adapters.lifecycle.standard_mix.observe_mix_artifact",
            return_value="observed-mix",
        ):
            self.assertEqual(observer(), "observed-mix")
        self.assertEqual(guard_calls, ["checked", "checked"])


class StandardLocalServiceAcceptanceRuntimeTests(unittest.TestCase):
    class _Harness(_StandardLocalServiceAcceptanceMixin):
        def __init__(self) -> None:
            self.recorded: list[dict[str, object]] = []

        def _record_evidence(self, document: dict[str, object]) -> ContentIdentity:
            self.recorded.append(document)
            return canonical_identity(document)

    def test_service_identity_output_process_and_http_probe(self) -> None:
        harness = self._Harness()
        id1 = harness._service_acceptance_identity(
            {"schema": "literate-ai/service-acceptance@1"},
            SimpleNamespace(evidence_identity=None),
        )
        id2 = harness._service_acceptance_identity(
            {"schema": "literate-ai/service-acceptance@1"},
            SimpleNamespace(evidence_identity=_cid("sdk-exec")),
        )
        self.assertNotEqual(id1, id2)
        self.assertTrue(harness.recorded[1]["schema"].endswith("@2"))

        contract = SimpleNamespace(
            stdout_limit_bytes=8,
            stderr_limit_bytes=8,
            process_timeout_seconds=10.0,
            identity=_cid("svc-contract"),
        )
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            out.write(b"ok")
            harness._check_service_output(out, err, contract)
            running = SimpleNamespace(poll=lambda: None)
            harness._check_service_process(
                running, out, err, contract, time.monotonic()
            )
            with self.assertRaisesRegex(
                LocalStandardLifecycleError, "process deadline"
            ):
                harness._check_service_process(
                    running, out, err, contract, time.monotonic() - 100.0
                )

            exited = SimpleNamespace(poll=lambda: 7)
            with self.assertRaises(PersistentServiceAcceptanceError) as ctx:
                harness._check_service_process(
                    exited, out, err, contract, time.monotonic(), phase="readiness"
                )
            self.assertEqual(ctx.exception.returncode, 7)
            self.assertEqual(ctx.exception.phase, "readiness")

            out.write(b"0123456789")
            with self.assertRaisesRegex(LocalStandardLifecycleError, "stdout"):
                harness._check_service_output(out, err, contract)

        with self.assertRaisesRegex(LocalStandardLifecycleError, "not typed"):
            harness._observe_service_request(object(), "http://127.0.0.1:1", [])

        # Loopback HTTP probe test (fast, ephemeral port, no external network).
        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = b'{"status":"ready"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        server = HTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            probe = ServiceHttpProbe(
                method="GET",
                path="/health",
                headers=(),
                body=None,
                expected_status=200,
                expected_headers=(),
                expected_json={"status": "ready"},
                expected_text_contains=(),
                expected_sse_events=(),
                timeout_seconds=5.0,
                response_limit_bytes=128,
            )
            obs: list[dict[str, object]] = []
            harness._observe_service_request(probe, f"http://127.0.0.1:{port}", obs)
            self.assertEqual(len(obs), 1)
            self.assertEqual(obs[0]["status"], 200)

            tiny_probe = replace(probe, response_limit_bytes=4)
            with self.assertRaisesRegex(LocalStandardLifecycleError, "byte budget"):
                harness._observe_service_request(
                    tiny_probe, f"http://127.0.0.1:{port}", []
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class StandardPythonLifecycleRuntimeTests(unittest.TestCase):
    def test_target_binding_document_and_reopen_refusals(self) -> None:
        profile = StandardPythonWheelCommandProfile(
            "pip", "python", "pyproject.toml", "python-wheel-lock.json", None
        )
        tc_id = _cid("py-tc")
        target = StandardPythonTarget(
            component_revision=_cid("rev"),
            packaging_flavor_revision_identity=_cid("flv"),
            packaging_profile_identity=profile.identity,
            build_system_resolver_identity=_cid("res"),
            build_system_toolchain_identity=tc_id,
            python_toolchain_identity=tc_id,
            manifest="pyproject.toml",
            lockfile="python-wheel-lock.json",
            python_command=("/usr/bin/python3",),
        )
        self.assertEqual(
            target.identity, canonical_identity(target.identity_document())
        )

        with self.assertRaisesRegex(ValueError, "locked profile"):
            replace(target, packaging_profile_identity=_cid("wrong-profile"))
        with self.assertRaisesRegex(ValueError, "selected interpreter"):
            replace(target, build_system_toolchain_identity=_cid("other-tc"))
        with self.assertRaisesRegex(ValueError, "exact interpreter command"):
            replace(target, python_command=())

        binding = StandardPythonBuildBinding(
            authorization_identity=_cid("auth"),
            component_revision=_cid("rev"),
            build_plan_identity=_cid("plan"),
            source_tree_identity=_cid("tree"),
            command_contract_identity=_cid("cmd"),
            packaging_flavor_revision_identity=_cid("flv"),
            packaging_profile_identity=profile.identity,
            python_toolchain_identity=tc_id,
        )
        self.assertEqual(binding.identity, canonical_identity(binding.to_dict()))
        with self.assertRaises(TypeError):
            StandardPythonBuildBinding(
                authorization_identity="not-cid",
                component_revision=_cid("rev"),
                build_plan_identity=_cid("plan"),
                source_tree_identity=_cid("tree"),
                command_contract_identity=_cid("cmd"),
                packaging_flavor_revision_identity=_cid("flv"),
                packaging_profile_identity=profile.identity,
                python_toolchain_identity=tc_id,
            )

        doc = {
            "schema": PYTHON_DEP_SCHEMA,
            "binding": binding.to_dict(),
            "source": {},
            "target_identity": _cid("t").uri,
            "installer_identity": _cid("i").uri,
            "install_process_identity": _cid("p").uri,
            "installed_tree_identity": _cid("tree").uri,
            "package_schemes": {},
            "projector_identities": {},
            "components": [],
            "edges": [],
            "files": [],
            "executable_paths": [],
        }
        raw = canonical_json_bytes(doc)
        expected = canonical_identity(doc)
        self.assertEqual(
            _require_dependency_document(raw, expected_identity=expected)["schema"],
            PYTHON_DEP_SCHEMA,
        )
        with self.assertRaisesRegex(DependencyObservationError, "sealed artifact"):
            _require_dependency_document(raw, expected_identity=_cid("other"))
        with self.assertRaisesRegex(DependencyObservationError, "unavailable"):
            _require_dependency_document(b"", expected_identity=expected)

        with self.assertRaises(TypeError):
            reopen_standard_python_dependency_records(
                raw,
                expected_identity="not-cid",
                binding=binding,
                source=object(),
                target=object(),
                files=(),
                executable_paths=(),
            )

        # Toolchain mismatch & case-colliding files refusal on real typed inputs.
        lock = PythonWheelLock(
            environment=(("python_version", "3.12"),),
            tags=("py3-none-any",),
            requirements=(),
            packages=(),
            edges=(),
        )
        source = PythonSourceAuthority.__new__(PythonSourceAuthority)
        object.__setattr__(source, "lock", lock)
        wheel_target = PythonWheelTarget.__new__(PythonWheelTarget)
        object.__setattr__(wheel_target, "toolchain_identity", _cid("other-tc").uri)
        with patch.object(PythonWheelTarget, "require_lock"):
            with self.assertRaisesRegex(
                DependencyObservationError, "another selected toolchain"
            ):
                reopen_standard_python_dependency_records(
                    raw,
                    expected_identity=expected,
                    binding=binding,
                    source=source,
                    target=wheel_target,
                    files=(),
                    executable_paths=(),
                )

            object.__setattr__(wheel_target, "toolchain_identity", tc_id.uri)
            colliding = (
                WheelPayload("site/Foo.py", 1, "a" * 64),
                WheelPayload("site/foo.py", 1, "b" * 64),
            )
            with self.assertRaisesRegex(
                DependencyObservationError, "unavailable or invalid"
            ):
                reopen_standard_python_dependency_records(
                    raw,
                    expected_identity=expected,
                    binding=binding,
                    source=source,
                    target=wheel_target,
                    files=colliding,
                    executable_paths=(),
                )
