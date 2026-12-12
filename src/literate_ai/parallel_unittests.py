"""Process-isolated unittest module execution; the caller owns checkpoints."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from literate_ai.adapters._processes import (
    ProcessTreeOwnership,
    create_process_tree_ownership,
    terminate_process_tree,
)
from literate_ai.parallel_unittest_timing import ModuleTiming

PROTOCOL = "literate-ai/parallel-unittest@1"
MAX_LOG_BYTES = 16 * 1024 * 1024
MAX_EVENT_BYTES = 256 * 1024
MAX_EVENTS_BYTES = 64 * 1024 * 1024
EVENTS_PER_POLL = 8
EVENT_KINDS = frozenset(
    {
        "start",
        "success",
        "skip",
        "expected_failure",
        "failure",
        "error",
        "unexpected_success",
        "subtest_failure",
        "subtest_error",
        "subtest_skip",
        "subtest_end",
        "fixture_skip",
        "fixture_teardown_skip",
        "fixture_error",
        "done",
    }
)


@dataclass(frozen=True)
class RemoteTest:
    description: str
    order: int

    def id(self) -> str:
        return self.description

    def shortDescription(self) -> None:  # noqa: N802
        return None

    def __str__(self) -> str:
        return self.description


@dataclass(frozen=True)
class ModuleGroup:
    module: str
    indices: tuple[int, ...]
    serial: bool


@dataclass
class RunningModule:
    group: ModuleGroup
    root: Path
    process: subprocess.Popen[bytes]
    ownership: ProcessTreeOwnership
    log: Any
    started: float
    scratch: Path
    offset: int = 0
    sequence: int = 0
    terminal: set[int] = field(default_factory=set)
    begun: set[int] = field(default_factory=set)
    statuses: dict[int, str] = field(default_factory=dict)
    done: bool = False
    failed: bool = False
    invalid: bool = False
    timing_disposition: str = "normal"
    exit_observed: bool = False


def available_workers(value: str | int = "auto") -> int:
    if value == "auto":
        if os.environ.get("LITAI_TEST_WORKER"):
            return 1
        discover = getattr(os, "process_cpu_count", os.cpu_count)
        return max(1, discover() or 1)
    try:
        count = int(value)
    except (ValueError, TypeError) as exc:
        raise ValueError("test workers must be 'auto' or a positive integer") from exc
    if isinstance(value, bool) or count < 1 or str(count) != str(value):
        raise ValueError("test workers must be 'auto' or a positive integer")
    return count


def module_groups(tests: Sequence[unittest.TestCase]) -> tuple[ModuleGroup, ...]:
    grouped: dict[str, list[int]] = {}
    serial: set[str] = set()
    for index, test in enumerate(tests):
        cls = type(test)
        module = cls.__module__
        if module == "__main__" or "<locals>" in cls.__qualname__:
            raise ValueError("parallel tests must be importable; use workers=1")
        if not test.id().startswith(module + "."):
            raise ValueError("parallel test IDs must name importable cases")
        grouped.setdefault(module, []).append(index)
        if getattr(sys.modules.get(module), "LITAI_TEST_SERIAL", False) or getattr(
            cls, "LITAI_TEST_SERIAL", False
        ):
            serial.add(module)
    return tuple(
        ModuleGroup(module, tuple(indices), module in serial)
        for module, indices in grouped.items()
    )


class ParallelSuite:
    """A TextTestRunner-compatible suite using validated worker event streams."""

    def __init__(
        self,
        tests: Sequence[unittest.TestCase],
        *,
        root: Path,
        directory: Path,
        workers: int,
        stream: TextIO,
        verbosity: int,
        outcome: Callable[[int, Mapping[str, object]], None],
        invalidate: Callable[[Sequence[int]], None],
        timeout: float = 3600,
    ) -> None:
        self.tests = tuple(tests)
        self.pending = list(module_groups(tests))
        self.root = root.resolve()
        self.directory = directory / uuid.uuid4().hex[:12]
        self.workers = workers
        self.stream = stream
        self.verbosity = verbosity
        self.outcome = outcome
        self.invalidate = invalidate
        self.timeout = timeout
        self.active: list[RunningModule] = []
        self.failed = False
        self.observed: list[RunningModule] = []

    def _timing(self, group: ModuleGroup, kind: str, **values: object) -> None:
        self.timing.emit(kind, module_id=group.indices[0], **values)

    def _observe_exit(self, worker: RunningModule) -> None:
        if not worker.exit_observed and worker.process.returncode is not None:
            worker.exit_observed = True
            self._timing(
                worker.group, "exit_observed", returncode=worker.process.returncode
            )

    def _start(self, group: ModuleGroup) -> RunningModule:
        self._timing(group, "setup_begin")
        directory = self.directory / str(group.indices[0])
        directory.mkdir(parents=True)
        # Scratch fixtures must not inherit this checkout's project authority
        # through ancestor discovery. Keep them outside the repository.
        scratch = Path(tempfile.mkdtemp(prefix="litai-pt-")).resolve()
        environment = dict(os.environ)
        for key in ("LITAI_EVIDENCE_RUN", "LITAI_EVIDENCE_PARENT"):
            environment.pop(key, None)
        for key, name in (
            ("TMPDIR", "tmp"),
            ("TEMP", "tmp"),
            ("TMP", "tmp"),
            ("OBJ_DIR", "objects"),
            ("BUILD_DIR", "build"),
            ("LITAI_CONFIG_DIR", "config"),
            ("LITAI_STATE_DIR", "state"),
        ):
            path = scratch / name
            path.mkdir(exist_ok=True)
            environment[key] = str(path)
        environment["LITAI_TEST_WORKER"] = str(group.indices[0])
        environment["LITAI_SESSION_ID"] = "pt" + str(group.indices[0])
        environment["PYTHON_TEST_WORKERS"] = "1"
        request = {
            "schema": PROTOCOL,
            "root": str(self.root),
            "scratch": str(scratch),
            "cases": [{"index": i, "id": self.tests[i].id()} for i in group.indices],
        }
        request_path = directory / "request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        ownership = create_process_tree_ownership()
        log = (directory / "output.log").open("wb")
        process = None
        try:
            self._timing(group, "spawn_begin")
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "literate_ai.parallel_unittest_worker",
                    str(request_path),
                ],
                cwd=self.root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                **ownership.popen_options,
            )
            returned_ns = time.monotonic_ns()
            # Bind ownership before diagnostic I/O, retaining the return sample.
            ownership.bind(process.pid)
            self._timing(
                group, "spawn_returned", offset_ns=returned_ns - self.timing.origin
            )
        except BaseException:
            if process is not None:
                terminate_process_tree(process, ownership=ownership)
                process.wait(timeout=5)
            log.close()
            ownership.release()
            shutil.rmtree(scratch)
            raise
        return RunningModule(
            group, directory, process, ownership, log, time.monotonic(), scratch
        )

    def _display(self, event: Mapping[str, object], symbol: str) -> None:
        if self.verbosity > 1:
            print(f"{event.get('description', '')} ... {symbol}", file=self.stream)
        elif self.verbosity:
            self.stream.write(symbol)
            self.stream.flush()

    def _event(self, worker: RunningModule, event: object, result: Any) -> None:
        if not isinstance(event, dict) or event.get("schema") != PROTOCOL:
            raise ValueError("invalid worker event schema")
        if (
            type(event.get("sequence")) is not int
            or event["sequence"] != worker.sequence
            or worker.done
        ):
            raise ValueError("worker event sequence is invalid")
        worker.sequence += 1
        kind = event.get("kind")
        if not isinstance(kind, str) or kind not in EVENT_KINDS:
            raise ValueError("unknown worker event kind")
        if kind == "done":
            if not isinstance(event.get("successful"), bool):
                raise ValueError("worker completion lacks its result")
            if event["successful"] and worker.terminal != set(worker.group.indices):
                raise ValueError("worker omitted selected test outcomes")
            if event["successful"] == worker.failed:
                raise ValueError("worker completion contradicts observed outcomes")
            worker.done = True
            return
        indices = event.get("indices")
        if (
            not isinstance(indices, list)
            or not indices
            or any(type(i) is not int or i not in worker.group.indices for i in indices)
            or len(set(indices)) != len(indices)
        ):
            raise ValueError("worker event names an unselected test")
        if not isinstance(event.get("description"), str):
            raise ValueError("worker event lacks a test description")
        if kind == "start":
            if len(indices) != 1 or indices[0] in worker.begun:
                raise ValueError("worker started a test twice")
            worker.begun.add(indices[0])
            result.testsRun += 1
            return
        fixture = kind in {"fixture_skip", "fixture_teardown_skip", "fixture_error"}
        if not fixture and any(i not in worker.begun for i in indices):
            raise ValueError("worker outcome precedes test start")
        if "status" not in event:
            raise ValueError("worker outcome lacks its status")
        status = event["status"]
        expected_status = {
            "success": "passed",
            "skip": "skipped",
            "fixture_skip": "skipped",
            "fixture_teardown_skip": None,
            "expected_failure": "skipped",
            "subtest_skip": None,
            "subtest_end": "skipped",
        }.get(kind, "failed")
        if status != expected_status:
            raise ValueError("worker outcome status is invalid")
        if status == "failed":
            from literate_ai.contracts.identity import ContentIdentity

            identity = event.get("failure_identity")
            if not isinstance(identity, str):
                raise ValueError("worker failure lacks its fingerprint")
            ContentIdentity.parse_uri(identity)
        if kind in {
            "failure",
            "error",
            "subtest_failure",
            "subtest_error",
            "fixture_error",
            "expected_failure",
        }:
            if not isinstance(event.get("detail"), str) or len(event["detail"]) > 32768:
                raise ValueError("worker failure diagnostic is invalid")
        if kind in {"skip", "subtest_skip", "fixture_skip", "fixture_teardown_skip"}:
            if not isinstance(event.get("reason"), str) or len(event["reason"]) > 4096:
                raise ValueError("worker skip lacks a bounded reason")
        if kind == "fixture_error":
            invalid = event.get("invalidate")
            if (
                not isinstance(invalid, list)
                or not invalid
                or any(
                    type(i) is not int or i not in worker.group.indices for i in invalid
                )
            ):
                raise ValueError("fixture invalidation names unselected tests")
            self.invalidate(invalid)
            worker.terminal.difference_update(invalid)
        if status is not None:
            for index in indices:
                if index in worker.terminal:
                    previous = worker.statuses[index]
                    if previous != "failed" or status not in {"failed", "skipped"}:
                        raise ValueError("worker emitted duplicate terminal outcomes")
                    if status == "skipped":
                        # A skipped teardown still contributes a raw skip, but
                        # cannot downgrade the case's already observed failure.
                        continue
                worker.terminal.add(index)
                worker.statuses[index] = status
                self.outcome(index, event)
        test = (
            RemoteTest(str(event["description"]), indices[0])
            if fixture or kind in {"subtest_failure", "subtest_error", "subtest_skip"}
            else self.tests[indices[0]]
        )
        if kind in {
            "failure",
            "error",
            "subtest_failure",
            "subtest_error",
            "fixture_error",
        }:
            detail = event.get("detail")
            if not isinstance(detail, str) or len(detail) > 32768:
                raise ValueError("worker failure diagnostic is invalid")
            target = (
                result.errors
                if kind in {"error", "subtest_error", "fixture_error"}
                else result.failures
            )
            target.append((test, detail))
            worker.failed = self.failed = True
            self._display(event, "E" if target is result.errors else "F")
        elif kind == "unexpected_success":
            result.unexpectedSuccesses.append(test)
            worker.failed = self.failed = True
            self._display(event, "u")
        elif kind in {"skip", "subtest_skip", "fixture_skip", "fixture_teardown_skip"}:
            reason = event.get("reason")
            if not isinstance(reason, str):
                raise ValueError("worker skip lacks a reason")
            result.skipped.append((test, reason))
            self._display(event, "s" if self.verbosity < 2 else f"skipped {reason!r}")
        elif kind == "expected_failure":
            result.expectedFailures.append((test, str(event.get("detail", ""))))
            self._display(event, "x")
        elif kind == "success":
            self._display(event, "." if self.verbosity < 2 else "ok")

    def _drain(self, worker: RunningModule, result: Any) -> bool:
        """Consume a bounded batch; return whether more bytes await validation."""
        path = worker.root / "events.jsonl"
        if not path.exists():
            return False
        if path.stat().st_size > MAX_EVENTS_BYTES:
            raise ValueError("worker event stream exceeds its bound")
        with path.open("rb") as stream:
            stream.seek(worker.offset)
            for _ in range(EVENTS_PER_POLL):
                line = stream.readline(MAX_EVENT_BYTES + 1)
                if not line:
                    return False
                if len(line) > MAX_EVENT_BYTES:
                    raise ValueError("worker event exceeds its bound")
                if not line.endswith(b"\n"):
                    return False
                self._event(worker, json.loads(line), result)
                worker.offset = stream.tell()
        return worker.offset < path.stat().st_size

    def _error(self, worker: RunningModule, error: BaseException, result: Any) -> None:
        from literate_ai.contracts.identity import canonical_identity

        # Attribute a crash to its active case, or to the case whose failing
        # teardown/cleanup was still running, rather than inventing a failure
        # for an earlier success or a case that never started.
        index = worker.group.indices[0]
        candidates = (
            worker.begun - worker.terminal,
            {i for i, status in worker.statuses.items() if status == "failed"},
            set(worker.group.indices) - worker.terminal,
        )
        for group in candidates:
            matching = next((i for i in worker.group.indices if i in group), None)
            if matching is not None:
                index = matching
                break
        self.invalidate(worker.group.indices)
        message = f"parallel test worker failed: {error}"
        event = {
            "status": "failed",
            "failure_identity": canonical_identity({"worker_error": message}).uri,
        }
        self.outcome(index, event)
        result.errors.append((self.tests[index], message + "\n"))
        worker.failed = self.failed = True
        worker.invalid = True
        worker.timing_disposition = (
            "deadline" if isinstance(error, TimeoutError) else "worker-error"
        )
        print(f"\n{message}; output retained at {worker.root}", file=self.stream)

    def _close(self, worker: RunningModule, *, retain_scratch: bool = False) -> None:
        self._observe_exit(worker)
        self._timing(
            worker.group, "cleanup_begin", disposition=worker.timing_disposition
        )
        try:
            # Also close surviving descendants after a normally exiting root.
            terminate_process_tree(worker.process, ownership=worker.ownership)
            try:
                worker.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.process.kill()
                worker.process.wait(timeout=5)
        finally:
            worker.ownership.release()
            worker.log.close()
        self._observe_exit(worker)
        self._timing(worker.group, "cleanup_complete")
        if retain_scratch:
            # Record the existing policy at process close, before draining any
            # remaining reports; this does not inspect or alter retained files.
            self._timing(worker.group, "scratch_retained")

    def _finish_failures(self, result: Any) -> None:
        # Other modules stop immediately. Give the failing module's ordinary
        # teardown/cleanup callbacks a bounded chance to report additional
        # diagnostics; unittest itself has already stopped case dispatch.
        cancelled: list[RunningModule] = []
        for worker in tuple(self.active):
            if not worker.failed:
                worker.timing_disposition = "peer-cancelled"
                self._timing(worker.group, "cancel_requested")
                self._close(worker, retain_scratch=True)
                self.active.remove(worker)
                cancelled.append(worker)
        deadline = time.monotonic() + 5
        for worker in self.active:
            if worker.invalid:
                continue
            try:
                worker_deadline = min(deadline, worker.started + self.timeout)
                while time.monotonic() < worker_deadline:
                    if (worker.root / "output.log").stat().st_size > MAX_LOG_BYTES:
                        raise ValueError("worker output exceeds its bound")
                    self._drain(worker, result)
                    if worker.process.poll() is not None:
                        self._observe_exit(worker)
                        if self._drain(worker, result):
                            continue
                        if not worker.done:
                            raise ValueError("worker exited without a complete report")
                        events = worker.root / "events.jsonl"
                        if events.exists() and events.stat().st_size != worker.offset:
                            raise ValueError("worker left an incomplete event")
                        if worker.process.returncode != 1:
                            raise ValueError("worker exit contradicts its report")
                        break
                    time.sleep(0.01)
            except (OSError, ValueError, TimeoutError) as exc:
                self._error(worker, exc, result)

        # Execution has stopped. Preserve complete per-case records already
        # flushed before cancellation, without starving the failing worker's
        # diagnostics. An interrupted final line supplies no reusable outcome.
        while cancelled and time.monotonic() < deadline:
            for worker in tuple(cancelled):
                try:
                    if not self._drain(worker, result):
                        cancelled.remove(worker)
                except (OSError, ValueError) as exc:
                    self._error(worker, exc, result)
                    cancelled.remove(worker)

    def __call__(self, result: Any) -> Any:
        print(
            f"parallel tests: {self.workers} workers; logs {self.directory}",
            file=self.stream,
        )
        self.timing = ModuleTiming(
            root=self.root,
            directory=self.directory,
            workers=self.workers,
            selected=[
                {
                    "module_id": group.indices[0],
                    "module": group.module,
                    "cases": len(group.indices),
                    "serial": group.serial,
                }
                for group in self.pending
            ],
            stream=self.stream,
        )
        completed = False
        try:
            while self.pending or self.active:
                finished: list[RunningModule] = []
                for worker in tuple(self.active):
                    try:
                        self._drain(worker, result)
                        if (worker.root / "output.log").stat().st_size > MAX_LOG_BYTES:
                            raise ValueError("worker output exceeds its bound")
                        if time.monotonic() - worker.started > self.timeout:
                            raise TimeoutError("worker exceeded its finite deadline")
                        if worker.process.poll() is not None:
                            self._observe_exit(worker)
                            if self._drain(worker, result):
                                continue
                            if (
                                worker.root / "events.jsonl"
                            ).exists() and worker.offset != (
                                worker.root / "events.jsonl"
                            ).stat().st_size:
                                raise ValueError("worker left an incomplete event")
                            if not worker.done:
                                raise ValueError(
                                    "worker exited without a complete report"
                                )
                            if worker.process.returncode != (1 if worker.failed else 0):
                                raise ValueError("worker exit contradicts its report")
                            finished.append(worker)
                    except (OSError, ValueError, TimeoutError) as exc:
                        self._error(worker, exc, result)
                if self.failed:
                    self._finish_failures(result)
                    break
                for worker in finished:
                    self._close(worker)
                    self.active.remove(worker)
                    self._timing(worker.group, "scratch_removal_begin")
                    shutil.rmtree(worker.scratch)
                    self._timing(worker.group, "scratch_removed")
                while self.pending and len(self.active) < self.workers:
                    group = self.pending[0]
                    if (group.serial and self.active) or any(
                        w.group.serial for w in self.active
                    ):
                        break
                    self.pending.pop(0)
                    try:
                        worker = self._start(group)
                        self.active.append(worker)
                        self.observed.append(worker)
                    except (OSError, ValueError) as exc:
                        from literate_ai.contracts.identity import canonical_identity

                        message = f"parallel test worker could not start: {exc}"
                        self.outcome(
                            group.indices[0],
                            {
                                "status": "failed",
                                "failure_identity": canonical_identity(
                                    {"worker_error": message}
                                ).uri,
                            },
                        )
                        result.errors.append(
                            (self.tests[group.indices[0]], message + "\n")
                        )
                        self.failed = True
                        self._timing(group, "launch_error")
                        break
                    if group.serial:
                        break
                if self.active:
                    time.sleep(0.01)
            completed = True
        finally:
            cleanup_completed = False
            try:
                for worker in self.active:
                    if not completed:
                        worker.timing_disposition = "interrupted"
                        self._timing(worker.group, "cancel_requested")
                    elif worker.failed and worker.timing_disposition == "normal":
                        worker.timing_disposition = "failed-report"
                    self._close(worker, retain_scratch=True)
                self.active.clear()
                cleanup_completed = True
                for worker in self.observed:
                    self._timing(
                        worker.group,
                        "report_observed",
                        done=worker.done,
                        failed=worker.failed,
                        invalid=worker.invalid,
                        terminal_cases=len(worker.terminal),
                    )
            finally:
                self.timing.close(
                    completed=completed and cleanup_completed, failed=self.failed
                )
        # Report failures by discovery order, irrespective of worker completion order.
        order = {id(test): index for index, test in enumerate(self.tests)}
        result.unexpectedSuccesses.sort(
            key=lambda test: order.get(id(test), len(order))
        )
        for records in (result.failures, result.errors):
            records.sort(
                key=lambda pair: (
                    pair[0].order
                    if isinstance(pair[0], RemoteTest)
                    else order.get(id(pair[0]), len(order))
                )
            )
        return result
