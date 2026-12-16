"""Portable fail-fast repair checkpoints for framework and derived-project tests."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import inspect
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TextIO

from literate_ai.application.pinned_test_dispatch import (
    DispatchAction,
    MemoryTestedTagStore,
    Pin,
    PinDispatchService,
    PinMarker,
    bind_gates_to_pins,
    pin_from_documentation_authority,
    pin_from_framework_tcb,
    suite_fallback_pin,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.contracts.known_test_failures import (
    KnownTestFailureAnnotation,
    KnownTestFailureOutcome,
    KnownTestFailureReport,
    KnownTestFailureSummary,
    TestOutcomeStatus,
)
from literate_ai.contracts.testing import ProjectTestReceipt
from literate_ai.diagnostics import report_progress
from literate_ai.evidence_ledger import (
    EvidenceNode,
    EvidenceRun,
    attach_run,
    open_run,
    record_subprocess,
)

SCHEMA_VERSION = 1
PYTHON_SCHEMA_VERSION = 4
PIN_CHECKPOINT_VERSION = PYTHON_SCHEMA_VERSION
GateRunner = Callable[..., int]


def _run_gate(runner: GateRunner, gate: str, node: EvidenceNode | None) -> int:
    if node is not None:
        try:
            parameters = inspect.signature(runner).parameters
        except (TypeError, ValueError):
            parameters = {}
        if "evidence_node" in parameters:
            return runner(gate, evidence_node=node)
    return runner(gate)


def _replace_with_windows_retry(
    temporary: Path,
    state_path: Path,
    *,
    platform_name: str | None = None,
) -> None:
    if (os.name if platform_name is None else platform_name) != "nt":
        os.replace(temporary, state_path)
        return
    # On Windows, MoveFileExW fails with ERROR_ACCESS_DENIED (5) or
    # ERROR_SHARING_VIOLATION (32) when a concurrent reader briefly holds
    # state_path open without FILE_SHARE_DELETE.
    deadline = time.monotonic() + 2.0
    delay = 0.005
    while True:
        try:
            os.replace(temporary, state_path)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.05)


def _atomic_write_json(state_path: Path, value: dict[str, object]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{state_path.name}.", dir=state_path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        _replace_with_windows_retry(temporary, state_path)
    finally:
        temporary.unlink(missing_ok=True)


class CheckpointMarkerStore:
    """Local repair markers keyed by pin hash, not by gate or test-file name."""

    def __init__(self, state_path: Path, suite: str) -> None:
        self.state_path = state_path
        self.suite = suite
        (
            loaded,
            node_ids,
            completion_order,
            annotations,
            revalidate,
            last_report,
        ) = _load_pin_checkpoint(state_path, suite)
        self._markers = loaded
        self.node_ids = node_ids
        self.completion_order = list(completion_order)
        self.annotations = {
            (item.pin_identity.uri, item.test_key): item for item in annotations
        }
        self.revalidate = set(revalidate)
        self.last_report = last_report

    def load(self, pin_identity: ContentIdentity) -> PinMarker | None:
        return self._markers.get(pin_identity.uri)

    def save(self, marker: PinMarker) -> None:
        previous = self._markers.get(marker.pin_identity.uri)
        previous_steps = () if previous is None else previous.completed_steps
        for step in marker.completed_steps:
            if step not in previous_steps and step not in self.completion_order:
                self.completion_order.append(step)
        self._markers[marker.pin_identity.uri] = marker
        self._store()

    def _store(self) -> None:
        _store_pin_checkpoint(
            self.state_path,
            self.suite,
            self._markers,
            self.node_ids,
            self.completion_order,
            tuple(self.annotations.values()),
            frozenset(self.revalidate),
            self.last_report,
        )

    def annotate(self, annotation: KnownTestFailureAnnotation) -> None:
        self.annotations[(annotation.pin_identity.uri, annotation.test_key)] = (
            annotation
        )
        self.revalidate.discard(annotation.identity.uri)
        self._store()

    def clear(self, pin_identity: ContentIdentity, test_key: str) -> bool:
        annotation = self.annotations.pop((pin_identity.uri, test_key), None)
        if annotation is None:
            return False
        self.revalidate.discard(annotation.identity.uri)
        self._store()
        return True

    def request_revalidation(
        self, pin_identity: ContentIdentity, test_key: str
    ) -> KnownTestFailureAnnotation | None:
        annotation = self.annotations.get((pin_identity.uri, test_key))
        if annotation is None:
            return None
        self.revalidate.add(annotation.identity.uri)
        self._store()
        return annotation

    def record_report(self, report: KnownTestFailureReport) -> None:
        if report.suite != self.suite:
            raise ValueError("known-failure report suite does not match checkpoint")
        self.last_report = report
        self._store()

    def repair_progress_matches_gate_prefix(
        self, gates: Sequence[str], gate_pins: Mapping[str, Pin]
    ) -> bool:
        """Accept repair state only when it is the exact current fail-fast prefix."""

        completed = tuple(self.completion_order)
        marker_steps = tuple(
            step for marker in self._markers.values() for step in marker.completed_steps
        )
        if len(completed) > len(gates) or completed != tuple(gates[: len(completed)]):
            return False
        if Counter(completed) != Counter(marker_steps):
            return False
        active_uris = {gate_pins[gate].identity.uri for gate in gates}
        if any(uri not in active_uris for uri in self._markers):
            return False
        for uri, marker in self._markers.items():
            expected = tuple(
                gate for gate in completed if gate_pins[gate].identity.uri == uri
            )
            if marker.completed_steps != expected:
                return False
        return set(self.node_ids).issubset(completed)

    def reset_repair_progress(self) -> None:
        """Start the next run at test one without discarding retained test debt."""

        self._markers.clear()
        self.node_ids.clear()
        self.completion_order.clear()
        if not self.annotations:
            reset_checkpoint(self.state_path)
            return
        self._store()

    def matching_annotation(
        self,
        pin_identity: ContentIdentity,
        test_key: str,
        context_identity: ContentIdentity | None,
        *,
        now: datetime | None = None,
    ) -> KnownTestFailureAnnotation | None:
        annotation = self.annotations.get((pin_identity.uri, test_key))
        if annotation is None or annotation.identity.uri in self.revalidate:
            return None
        return (
            annotation
            if annotation.matches(
                pin_identity=pin_identity,
                test_key=test_key,
                context_identity=context_identity,
                now=now,
            )
            else None
        )

    def clear_successful_annotation(
        self,
        pin_identity: ContentIdentity,
        test_key: str,
        context_identity: ContentIdentity | None,
        *,
        release_evidence: bool = False,
        now: datetime | None = None,
    ) -> bool:
        annotation = self.annotations.get((pin_identity.uri, test_key))
        if annotation is None:
            return False
        if annotation.identity.uri in self.revalidate or (
            release_evidence
            and annotation.matches(
                pin_identity=pin_identity,
                test_key=test_key,
                context_identity=context_identity,
                now=now,
            )
        ):
            return self.clear(pin_identity, test_key)
        return False


def _load_pin_checkpoint(
    state_path: Path, suite: str
) -> tuple[
    dict[str, PinMarker],
    dict[str, str],
    tuple[str, ...],
    tuple[KnownTestFailureAnnotation, ...],
    frozenset[str],
    KnownTestFailureReport | None,
]:
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
        return {}, {}, (), (), frozenset(), None
    if (
        not isinstance(value, dict)
        or value.get("v") != PIN_CHECKPOINT_VERSION
        or value.get("s") != suite
        or not set(value).issubset(
            {
                "v",
                "s",
                "pins",
                "nodes",
                "completion_order",
                "known_failures",
                "revalidate",
                "last_report",
            }
        )
    ):
        return {}, {}, (), (), frozenset(), None
    raw_pins = value.get("pins")
    if not isinstance(raw_pins, dict):
        return {}, {}, (), (), frozenset(), None
    markers: dict[str, PinMarker] = {}
    for uri, payload in raw_pins.items():
        if not isinstance(uri, str) or not isinstance(payload, dict):
            return {}, {}, (), (), frozenset(), None
        completed = payload.get("ok")
        if not isinstance(completed, list) or any(
            not isinstance(item, str) for item in completed
        ):
            return {}, {}, (), (), frozenset(), None
        try:
            identity = ContentIdentity.parse_uri(uri)
        except (TypeError, ValueError):
            return {}, {}, (), (), frozenset(), None
        markers[uri] = PinMarker(identity, tuple(completed))
    node_ids = value.get("nodes", {})
    if not isinstance(node_ids, dict):
        return {}, {}, (), (), frozenset(), None
    nodes = {
        key: node_id
        for key, node_id in node_ids.items()
        if isinstance(key, str) and isinstance(node_id, str)
    }
    raw_completion_order = value.get("completion_order", [])
    if not isinstance(raw_completion_order, list) or any(
        not isinstance(item, str) for item in raw_completion_order
    ):
        return {}, {}, (), (), frozenset(), None
    completion_order = tuple(raw_completion_order)
    raw_annotations = value.get("known_failures", [])
    raw_revalidate = value.get("revalidate", [])
    if (
        not isinstance(raw_annotations, list)
        or not isinstance(raw_revalidate, list)
        or any(not isinstance(item, str) for item in raw_revalidate)
    ):
        return {}, {}, (), (), frozenset(), None
    try:
        annotations = tuple(
            KnownTestFailureAnnotation.from_dict(
                item, path=f"checkpoint.known_failures[{index}]"
            )
            for index, item in enumerate(raw_annotations)
        )
    except (TypeError, ValueError):
        return {}, {}, (), (), frozenset(), None
    keys = [(item.pin_identity.uri, item.test_key) for item in annotations]
    identities = {item.identity.uri for item in annotations}
    if len(keys) != len(set(keys)) or not set(raw_revalidate).issubset(identities):
        return {}, {}, (), (), frozenset(), None
    raw_report = value.get("last_report")
    try:
        last_report = (
            None
            if raw_report is None
            else KnownTestFailureReport.from_dict(
                raw_report, path="checkpoint.last_report"
            )
        )
    except (TypeError, ValueError):
        return {}, {}, (), (), frozenset(), None
    if last_report is not None and last_report.suite != suite:
        return {}, {}, (), (), frozenset(), None
    return (
        markers,
        nodes,
        completion_order,
        annotations,
        frozenset(raw_revalidate),
        last_report,
    )


def _store_pin_checkpoint(
    state_path: Path,
    suite: str,
    markers: Mapping[str, PinMarker],
    node_ids: Mapping[str, str],
    completion_order: Sequence[str] = (),
    annotations: Sequence[KnownTestFailureAnnotation] = (),
    revalidate: frozenset[str] = frozenset(),
    last_report: KnownTestFailureReport | None = None,
) -> None:
    _atomic_write_json(
        state_path,
        {
            "v": PIN_CHECKPOINT_VERSION,
            "s": suite,
            "pins": {
                uri: {"ok": list(marker.completed_steps)}
                for uri, marker in sorted(markers.items())
            },
            "nodes": dict(node_ids),
            "completion_order": list(completion_order),
            "known_failures": [
                item.to_dict()
                for item in sorted(annotations, key=lambda item: item.identity.uri)
            ],
            "revalidate": sorted(revalidate),
            "last_report": None if last_report is None else last_report.to_dict(),
        },
    )


def _try_framework_pins(root: Path) -> tuple[Pin, Pin] | None:
    try:
        from literate_ai.adapters.project_lifecycle_driver import (
            ProjectLifecycleDriverAdapterError,
            lifecycle_driver_implementation_identity,
        )
        from literate_ai.application.project_authority import (
            AUTHORITY_REVIEW_MARKER,
            AUTHORITY_REVIEW_PLACEHOLDER,
            documentation_path_is_execution_queue,
        )
        from literate_ai.projects import (
            ProjectError,
            discover_project,
            documentation_files,
        )
    except ImportError:
        return None
    try:
        project = discover_project(root)
        if project is None or project.definition.lifecycle_driver is None:
            return None
        tcb_identity = lifecycle_driver_implementation_identity(
            project, project.definition.lifecycle_driver
        )
        placeholder = AUTHORITY_REVIEW_PLACEHOLDER.encode("utf-8")
        documents: list[dict[str, str]] = []
        for path in documentation_files(project):
            relative = path.relative_to(project.root).as_posix()
            if documentation_path_is_execution_queue(relative):
                continue
            content = path.read_bytes()
            digest = hashlib.sha256(
                AUTHORITY_REVIEW_MARKER.sub(b"", content).replace(placeholder, b"")
            ).hexdigest()
            documents.append({"path": relative, "identity": "sha256:" + digest})
        docs_identity = canonical_identity(
            {
                "schema": "literate-ai/documentation-authority-pin@1",
                "project_definition": project.definition.identity.uri,
                "documentation": documents,
            }
        )
    except (
        ProjectError,
        ProjectLifecycleDriverAdapterError,
        OSError,
        TypeError,
        ValueError,
        UnicodeError,
    ):
        return None
    return (
        pin_from_framework_tcb(tcb_identity, declared_inputs=("lifecycle-driver-tcb",)),
        pin_from_documentation_authority(
            docs_identity, declared_inputs=("documentation-authority",)
        ),
    )


def _resolve_gate_pins(
    root: Path, suite: str, gates: Sequence[str]
) -> tuple[dict[str, Pin], bool]:
    framework = _try_framework_pins(root)
    if framework is None:
        pin = suite_fallback_pin(suite, gates)
        return {gate: pin for gate in gates}, False
    return bind_gates_to_pins(gates, tcb=framework[0], docs=framework[1]), True


def _unittest_source_members(
    root: Path,
    tests: Sequence[unittest.TestCase],
    test_keys: Sequence[str],
) -> tuple[tuple[dict[str, str], ...], bool]:
    members: list[dict[str, str]] = []
    complete = True
    for test, test_key in zip(tests, test_keys, strict=True):
        test_class = type(test)
        module = test_class.__module__
        qualifier = test_class.__qualname__
        source_path = inspect.getsourcefile(test_class)
        source: bytes | None = None
        source_label = f"{module}.{qualifier}"
        if source_path is not None:
            path = Path(source_path)
            try:
                source = path.read_bytes()
                try:
                    source_label = path.resolve().relative_to(root.resolve()).as_posix()
                except (OSError, ValueError):
                    source_label = f"module:{module}"
            except OSError:
                source = None
        if source is None:
            try:
                source = inspect.getsource(test_class).encode("utf-8")
            except (OSError, TypeError, UnicodeError):
                complete = False
                source = b""
        members.append(
            {
                "test_key": test_key,
                "source": source_label,
                "sha256": hashlib.sha256(source).hexdigest(),
            }
        )
    return tuple(members), complete


def _resolve_unittest_pin(
    root: Path,
    steps: Sequence[str],
    tests: Sequence[unittest.TestCase],
) -> tuple[Pin, bool]:
    framework = _try_framework_pins(root)
    if framework is None:
        base = suite_fallback_pin("python-unittest", steps)
    else:
        base = replace(
            framework[0],
            pipeline=tuple(steps),
            declared_inputs=("python-unittest",),
        )
    members, complete = _unittest_source_members(root, tests, steps)
    identity = canonical_identity(
        {
            "schema": "literate-ai/python-unittest-source-pin@1",
            "authority": base.identity.uri,
            "tests": members,
            "complete": complete,
        }
    )
    return Pin(
        identity=identity,
        kind=base.kind,
        coordinate=base.coordinate,
        pipeline=tuple(steps),
        declared_inputs=(*base.declared_inputs, "python-test-sources"),
        own_identity=base.identity,
    ), complete and framework is not None


def _optional_receipts(root: Path) -> MemoryTestedTagStore:
    try:
        from literate_ai.contracts.testing import (
            PROJECT_TEST_RECEIPT_FINALIZED_CANDIDATE_SCHEMA,
            PROJECT_TEST_RECEIPT_SCHEMA,
            ProjectTestReceiptFinalizedCandidate,
        )
        from literate_ai.projects import discover_project
    except ImportError:
        return MemoryTestedTagStore()
    try:
        project = discover_project(root)
        relative = None if project is None else project.definition.test_receipt
        if project is None or relative is None:
            return MemoryTestedTagStore()
        target = project.root.joinpath(*Path(relative).parts)
        if target.is_symlink() or not target.is_file():
            return MemoryTestedTagStore()
        value = json.loads(target.read_text(encoding="utf-8"))
        schema = value.get("schema") if isinstance(value, dict) else None
        if schema == PROJECT_TEST_RECEIPT_FINALIZED_CANDIDATE_SCHEMA:
            receipt = ProjectTestReceiptFinalizedCandidate.from_dict(value).receipt
        elif schema == PROJECT_TEST_RECEIPT_SCHEMA:
            receipt = ProjectTestReceipt.from_dict(value)
        else:
            return MemoryTestedTagStore()
    except (OSError, UnicodeError, TypeError, ValueError, json.JSONDecodeError):
        return MemoryTestedTagStore()
    if not isinstance(receipt, ProjectTestReceipt):
        return MemoryTestedTagStore()
    return MemoryTestedTagStore((receipt,))


def plan_identity(suite: str, tests: Sequence[str]) -> str:
    encoded = json.dumps([suite, *tests], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_completed(state_path: Path, suite: str, tests: Sequence[str]) -> list[str]:
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
        return []
    if not isinstance(value, dict) or value.get("v") != SCHEMA_VERSION:
        return []
    if value.get("s") != suite or value.get("p") != plan_identity(suite, tests):
        return []
    completed = value.get("ok")
    if not isinstance(completed, list) or any(
        not isinstance(item, str) for item in completed
    ):
        return []
    prefix = list(tests[: len(completed)])
    return completed if completed == prefix else []


def store_completed(
    state_path: Path,
    suite: str,
    tests: Sequence[str],
    completed: Sequence[str],
) -> None:
    _atomic_write_json(
        state_path,
        {
            "v": SCHEMA_VERSION,
            "s": suite,
            "p": plan_identity(suite, tests),
            "ok": list(completed),
        },
    )


def _load_node_ids(
    state_path: Path, suite: str, tests: Sequence[str]
) -> dict[str, str]:
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
        return {}
    if (
        not isinstance(value, dict)
        or value.get("v") != SCHEMA_VERSION
        or value.get("s") != suite
        or value.get("p") != plan_identity(suite, tests)
    ):
        return {}
    node_ids = value.get("nodes", {})
    if not isinstance(node_ids, dict):
        return {}
    return {
        key: node_id
        for key, node_id in node_ids.items()
        if isinstance(key, str) and isinstance(node_id, str)
    }


def _store_completed_with_nodes(
    state_path: Path,
    suite: str,
    tests: Sequence[str],
    completed: Sequence[str],
    node_ids: dict[str, str],
) -> None:
    _atomic_write_json(
        state_path,
        {
            "v": SCHEMA_VERSION,
            "s": suite,
            "p": plan_identity(suite, tests),
            "ok": list(completed),
            "nodes": dict(node_ids),
        },
    )


def reset_checkpoint(state_path: Path) -> None:
    state_path.unlink(missing_ok=True)


def run_gates(
    *,
    suite: str,
    gates: Sequence[str],
    state_path: Path,
    runner: GateRunner,
    evidence_run: EvidenceRun | None = None,
    evidence_parent: str | None = None,
    project_root: Path | None = None,
    gate_pins: Mapping[str, Pin] | None = None,
    dispatch: PinDispatchService | None = None,
) -> int:
    if not gates or len(set(gates)) != len(gates):
        raise ValueError("gates must be a non-empty sequence of unique names")
    root = project_root or Path.cwd()
    if evidence_run is None:
        evidence_run = attach_run(root)
    catalog, source_complete = (
        (dict(gate_pins), True)
        if gate_pins is not None
        else _resolve_gate_pins(root, suite, gates)
    )
    missing = [gate for gate in gates if gate not in catalog]
    if missing:
        raise ValueError(f"gate {missing[0]!r} has no pin")
    markers = CheckpointMarkerStore(state_path, suite)
    if not source_complete:
        # A suite name is a diagnostic coordinate, not a dependency identity.
        markers.reset_repair_progress()
    if not markers.repair_progress_matches_gate_prefix(gates, catalog):
        print("checkpoint: gate plan changed; reset repair progress", flush=True)
        markers.reset_repair_progress()
    resumed_repair = bool(markers.completion_order)
    receipts = dispatch.receipts if dispatch is not None else _optional_receipts(root)
    if not source_complete:
        receipts = MemoryTestedTagStore()
    service = PinDispatchService(markers=markers, receipts=receipts)
    unique_pins: dict[str, Pin] = {}
    for gate in gates:
        pin = catalog[gate]
        unique_pins.setdefault(pin.identity.uri, pin)
    decisions = {
        item.pin.identity.uri: item
        for item in service.evaluate(tuple(unique_pins.values()))
    }
    for gate in gates:
        pin = catalog[gate]
        scheduled = decisions[pin.identity.uri]
        skip_tested = scheduled.action is DispatchAction.SKIP
        skip_marker = gate in scheduled.completed_steps
        if skip_tested or skip_marker:
            reason = (
                "pin tested at current hash"
                if skip_tested
                else "passed earlier in this repair run"
            )
            print(f"checkpoint: skip {gate} ({reason})", flush=True)
            if evidence_run is not None:
                context = evidence_run.node(
                    f"release/gate/{suite}/{gate}",
                    operation="release.gate.checkpoint",
                    parent=evidence_parent,
                    pins={"gate": gate, "pin": pin.identity.uri},
                )
                with context as node:
                    node.skip(reason, evidence_node_id=markers.node_ids.get(gate))
            continue
        print(f"checkpoint: run {gate}", flush=True)
        if evidence_run is None:
            result = runner(gate)
        else:
            context = evidence_run.node(
                f"release/gate/{suite}/{gate}",
                operation="release.gate.checkpoint",
                parent=evidence_parent,
                pins={"gate": gate, "pin": pin.identity.uri},
            )
            with context as node:
                result = _run_gate(runner, gate, node)
        if result != 0:
            reusable = (
                sum(len(item.completed_steps) for item in decisions.values())
                if source_complete
                else 0
            )
            print(
                "checkpoint: stop after "
                f"{gate} failed; {reusable} gate(s) remain reusable",
                file=sys.stderr,
                flush=True,
            )
            return result
        marker = service.record_step(pin, gate)
        decisions[pin.identity.uri] = replace(
            scheduled,
            action=DispatchAction.RESUME,
            completed_steps=marker.completed_steps,
        )
        if evidence_run is not None:
            markers.node_ids[gate] = node.node_id
            markers.save(marker)
    markers.reset_repair_progress()
    if resumed_repair:
        print(
            "checkpoint: repaired gate plan completed; reset and rerun from "
            "gate one for release evidence",
            flush=True,
        )
        return 2
    print("checkpoint: complete; reset to the beginning for the next run", flush=True)
    return 0


def _suite_selection(
    suite: unittest.TestSuite,
) -> tuple[tuple[unittest.TestCase, ...], tuple[str, ...]]:
    """The runner's exact ordered tests and their unique report keys."""

    tests = tuple(_flatten(suite))
    test_ids = tuple(test.id() for test in tests)
    if not test_ids:
        raise ValueError("test discovery must return at least one test")
    totals = Counter(test_ids)
    occurrences: Counter[str] = Counter()
    test_keys: list[str] = []
    for test_id in test_ids:
        occurrences[test_id] += 1
        test_keys.append(
            test_id if totals[test_id] == 1 else f"{test_id}#{occurrences[test_id]}"
        )
    return tests, tuple(test_keys)


UNITTEST_SELECTION_SCHEMA = "literate-ai/python-unittest-selection@1"


def unittest_selection(
    root: Path,
    *,
    start_directory: str = "tests",
    pattern: str = "test*.py",
    shard: str | None = None,
    durations_path: Path | None = None,
) -> dict[str, object]:
    """Discover exactly what the runner would run, before running anything."""

    from literate_ai.parallel_unittests import load_module_durations

    root = root.resolve()
    if shard is None:
        start = Path(start_directory)
        suite = unittest.defaultTestLoader.discover(
            str(start if start.is_absolute() else root / start),
            pattern=pattern,
            top_level_dir=str(root),
        )
    else:
        modules = select_unittest_modules(
            root,
            start_directory=start_directory,
            pattern=pattern,
            shard=shard,
            durations=(
                load_module_durations(durations_path) if durations_path else None
            ),
        )
        suite = _load_modules_suite(root, modules)
    tests, test_keys = _suite_selection(suite)
    framework = _try_framework_pins(root)
    authority = (
        suite_fallback_pin("python-unittest", test_keys)
        if framework is None
        else replace(
            framework[0],
            pipeline=test_keys,
            declared_inputs=("python-unittest",),
        )
    ).identity
    members, complete = _unittest_source_members(root, tests, test_keys)
    pin, _pinned = _resolve_unittest_pin(root, test_keys, tests)
    return {
        "schema": UNITTEST_SELECTION_SCHEMA,
        "start_directory": start_directory,
        "pattern": pattern,
        "keys": list(test_keys),
        "authority": authority.uri,
        "members": list(members),
        "complete": complete,
        "pin": pin.identity.uri,
    }


def unittest_selection_pin(
    authority: ContentIdentity,
    members: Sequence[Mapping[str, str]],
    complete: bool,
) -> ContentIdentity:
    """Recompute the runner's source pin from an authority and source members."""

    return canonical_identity(
        {
            "schema": "literate-ai/python-unittest-source-pin@1",
            "authority": authority.uri,
            "tests": [dict(item) for item in members],
            "complete": complete,
        }
    )


def _flatten(suite: unittest.TestSuite) -> Iterable[unittest.TestCase]:
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _flatten(test)
        else:
            yield test


class _CheckpointResult(unittest.TextTestResult):
    def __init__(
        self,
        *args: object,
        passed: list[str],
        test_keys: dict[int, list[str]],
        case_ids: Mapping[str, str],
        invalidate_keys: Callable[[Sequence[str]], None],
        record: Callable[[str], None],
        record_outcome: Callable[
            [str, TestOutcomeStatus, ContentIdentity | None], None
        ],
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._passed = passed
        self._test_keys = {key: list(values) for key, values in test_keys.items()}
        self._case_ids = case_ids
        self._invalidate_keys = invalidate_keys
        self._active_keys: dict[int, str] = {}
        self._finished_keys: set[str] = set()
        self._failed_keys: set[str] = set()
        self._subtest_skipped: set[int] = set()
        self._record = record
        self._record_outcome = record_outcome

    def startTest(self, test: unittest.TestCase) -> None:  # noqa: N802
        super().startTest(test)
        self._subtest_skipped.discard(id(test))
        keys = self._test_keys.get(id(test), [])
        if keys:
            self._active_keys[id(test)] = keys.pop(0)

    def stopTest(self, test: unittest.TestCase) -> None:  # noqa: N802
        if id(test) in self._subtest_skipped and not any(
            key in self._finished_keys for key in self._keys_for(test)
        ):
            self._record_result(test, TestOutcomeStatus.SKIPPED)
            self._record_known(test)
        super().stopTest(test)

    def _keys_for(self, test: unittest.TestCase) -> list[str]:
        key = self._active_keys.get(id(test))
        if key is not None:
            return [key]
        scope = test.id().partition(" (")[2].removesuffix(")")
        return [
            key
            for key, name in self._case_ids.items()
            if scope and name.startswith(scope + ".")
        ]

    def _record_known(self, test: unittest.TestCase) -> None:
        for key in self._keys_for(test):
            if key not in self._failed_keys:
                self._record(key)

    def addSuccess(self, test: unittest.TestCase) -> None:  # noqa: N802
        super().addSuccess(test)
        self._record_result(test, TestOutcomeStatus.PASSED)
        self._record_known(test)

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:  # noqa: N802
        super().addSkip(test, reason)
        if id(test) not in self._active_keys and test.id().startswith(
            ("tearDownClass (", "tearDownModule (")
        ):
            # A skipped teardown is a fixture diagnostic, not a skipped body.
            return
        parent = getattr(test, "test_case", None)
        if parent is not None:
            self._subtest_skipped.add(id(parent))
        else:
            self._record_result(test, TestOutcomeStatus.SKIPPED)
            self._record_known(test)

    def addExpectedFailure(  # noqa: N802
        self,
        test: unittest.TestCase,
        err: tuple[type[BaseException], BaseException, object],
    ) -> None:
        super().addExpectedFailure(test, err)
        self._record_result(test, TestOutcomeStatus.SKIPPED)
        self._record_known(test)

    def addFailure(  # noqa: N802
        self,
        test: unittest.TestCase,
        err: tuple[type[BaseException], BaseException, object],
    ) -> None:
        super().addFailure(test, err)
        self._record_result(test, TestOutcomeStatus.FAILED, _failure_identity(err))

    def addError(  # noqa: N802
        self,
        test: unittest.TestCase,
        err: tuple[type[BaseException], BaseException, object],
    ) -> None:
        super().addError(test, err)
        self._record_result(test, TestOutcomeStatus.FAILED, _failure_identity(err))

    def addSubTest(self, test, subtest, err) -> None:  # noqa: N802
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._record_result(test, TestOutcomeStatus.FAILED, _failure_identity(err))

    def addUnexpectedSuccess(self, test) -> None:  # noqa: N802
        super().addUnexpectedSuccess(test)
        self._record_result(
            test, TestOutcomeStatus.FAILED, _unexpected_success_identity()
        )

    def _record_result(
        self,
        test: unittest.TestCase,
        status: TestOutcomeStatus,
        failure_identity: ContentIdentity | None = None,
    ) -> None:
        keys = self._keys_for(test)
        if status is TestOutcomeStatus.SKIPPED and id(test) not in self._active_keys:
            keys = [key for key in keys if key not in self._finished_keys]
        if status is TestOutcomeStatus.FAILED and id(test) not in self._active_keys:
            self._invalidate_keys(keys)
            keys = (
                [
                    next(
                        (key for key in keys if key not in self._finished_keys),
                        keys[-1],
                    )
                ]
                if keys
                else []
            )
        for key in keys:
            if status is TestOutcomeStatus.FAILED:
                self._failed_keys.add(key)
            elif key in self._failed_keys:
                continue
            self._record_outcome(key, status, failure_identity)
            self._finished_keys.add(key)


def _unexpected_success_identity() -> ContentIdentity:
    return canonical_identity(
        {
            "schema": "literate-ai/test-failure-fingerprint@1",
            "exception": "unittest.unexpectedSuccess",
            "message": "expected failure unexpectedly succeeded",
        }
    )


def _failure_identity(
    error: tuple[type[BaseException], BaseException, object],
) -> ContentIdentity:
    exception_type, exception, _traceback = error
    return canonical_identity(
        {
            "schema": "literate-ai/test-failure-fingerprint@1",
            "exception": f"{exception_type.__module__}.{exception_type.__qualname__}",
            "message": str(exception)[:4096],
        }
    )


def _write_known_failure_report(
    path: Path | None, report: KnownTestFailureReport
) -> None:
    if path is not None:
        _atomic_write_json(path, report.to_dict())


def _load_reusable_tests(
    state_path: Path,
    suite: str,
    tests: Sequence[str],
    fingerprints: dict[str, str],
) -> list[str]:
    """Legacy fingerprint checkpoints are not reusable; pin-hash markers are."""

    del fingerprints
    markers, _nodes, _order, _annotations, _revalidate, _report = _load_pin_checkpoint(
        state_path, suite
    )
    if len(markers) != 1:
        return []
    completed = next(iter(markers.values())).completed_steps
    available = set(tests)
    return [item for item in tests if item in completed and item in available]


def _store_reusable_tests(
    state_path: Path,
    suite: str,
    tests: Sequence[str],
    fingerprints: dict[str, str],
    completed: Sequence[str],
) -> None:
    del tests, fingerprints
    identity = suite_fallback_pin(suite, completed).identity
    _store_pin_checkpoint(
        state_path,
        suite,
        {identity.uri: PinMarker(identity, tuple(completed))},
        {},
        completed,
    )


def run_unittest_suite(
    suite: unittest.TestSuite,
    *,
    state_path: Path,
    stream: TextIO,
    verbosity: int = 1,
    pin: Pin | None = None,
    dispatch: PinDispatchService | None = None,
    project_root: Path | None = None,
    context_identity: ContentIdentity | None = None,
    release_evidence: bool = False,
    report_path: Path | None = None,
    now: datetime | None = None,
    workers: str | int = 1,
    worker_timeout: float = 3600,
    module_durations: Mapping[str, float] | None = None,
    fresh: bool = False,
    fresh_test_results: list[bool] | None = None,
) -> int:
    from literate_ai.parallel_unittests import ParallelSuite, available_workers

    worker_count = available_workers(workers)
    if not 0 < worker_timeout < float("inf"):
        raise ValueError("worker timeout must be positive and finite")
    state_path = state_path.resolve()
    tests = tuple(_flatten(suite))
    test_ids = tuple(test.id() for test in tests)
    if not test_ids:
        raise ValueError("test discovery must return at least one test")
    totals = Counter(test_ids)
    occurrences: Counter[str] = Counter()
    test_keys: list[str] = []
    for test_id in test_ids:
        occurrences[test_id] += 1
        test_keys.append(
            test_id if totals[test_id] == 1 else f"{test_id}#{occurrences[test_id]}"
        )
    test_key_by_object: dict[int, list[str]] = {}
    for test, key in zip(tests, test_keys, strict=True):
        test_key_by_object.setdefault(id(test), []).append(key)
    root = project_root or Path.cwd()
    if pin is None:
        bound, source_complete = _resolve_unittest_pin(root, test_keys, tests)
    else:
        bound, source_complete = pin, True
    if bound.pipeline != tuple(test_keys):
        bound = replace(bound, pipeline=tuple(test_keys))
    markers = CheckpointMarkerStore(state_path, "python-unittest")
    if not source_complete:
        markers.reset_repair_progress()
    receipts = dispatch.receipts if dispatch is not None else _optional_receipts(root)
    if not source_complete:
        receipts = MemoryTestedTagStore()
    service = PinDispatchService(markers=markers, receipts=receipts)
    fresh = fresh or release_evidence
    scheduled = service.evaluate((bound,))[0]
    if scheduled.action is DispatchAction.SKIP and not fresh:
        print(
            f"checkpoint: skip {len(test_keys)} Python test(s) (pin tested at "
            f"{bound.identity.uri})",
            file=stream,
        )
        return 0
    passed = (
        [] if fresh else [key for key in test_keys if key in scheduled.completed_steps]
    )
    passed_set = set(passed)
    annotations = {
        key: annotation
        for key in test_keys
        if source_complete
        and not fresh
        and (
            annotation := markers.matching_annotation(
                bound.identity, key, context_identity, now=now
            )
        )
        is not None
    }
    remaining = unittest.TestSuite(
        test
        for test, key in zip(tests, test_keys, strict=True)
        if key not in passed_set and key not in annotations
    )
    if passed:
        print(
            f"checkpoint: skip {len(passed)} previously passing Python test(s)",
            file=stream,
        )
    for key, annotation in annotations.items():
        print(
            "checkpoint: known-failure "
            f"{key} ({annotation.cause.value}; {annotation.reason})",
            file=stream,
        )

    completed_set = set(passed)
    previous_outcomes = (
        {item.test_key: item for item in markers.last_report.outcomes}
        if markers.last_report is not None
        and markers.last_report.pin_identity == bound.identity
        else {}
    )
    outcomes = {
        key: (
            previous_outcomes[key]
            if key in previous_outcomes
            and previous_outcomes[key].status
            in {TestOutcomeStatus.PASSED, TestOutcomeStatus.SKIPPED}
            else KnownTestFailureOutcome(key, TestOutcomeStatus.PASSED)
        )
        for key in passed
    }
    outcomes.update(
        {
            key: KnownTestFailureOutcome(
                key,
                TestOutcomeStatus.KNOWN_FAILURE,
                failure_identity=annotation.failure_identity,
                annotation_identity=annotation.identity,
            )
            for key, annotation in annotations.items()
        }
    )

    def make_report() -> KnownTestFailureReport:
        ordered_outcomes = tuple(outcomes[key] for key in test_keys if key in outcomes)
        counts = Counter(item.status for item in ordered_outcomes)
        return KnownTestFailureReport(
            suite="python-unittest",
            pin_identity=bound.identity,
            context_identity=context_identity,
            release_evidence=release_evidence,
            summary=KnownTestFailureSummary(
                selected=len(test_keys),
                executed=(
                    counts[TestOutcomeStatus.PASSED] + counts[TestOutcomeStatus.FAILED]
                ),
                passed=counts[TestOutcomeStatus.PASSED],
                failed=counts[TestOutcomeStatus.FAILED],
                known_failed=counts[TestOutcomeStatus.KNOWN_FAILURE],
                skipped=counts[TestOutcomeStatus.SKIPPED],
            ),
            outcomes=ordered_outcomes,
        )

    def record(test_key: str) -> None:
        completed_set.add(test_key)
        markers.last_report = make_report()
        service.record_step(bound, test_key)

    def record_outcome(
        test_key: str,
        status: TestOutcomeStatus,
        failure_identity: ContentIdentity | None,
    ) -> None:
        outcomes[test_key] = KnownTestFailureOutcome(
            test_key, status, failure_identity=failure_identity
        )

    def invalidate_keys(invalid_keys: Sequence[str]) -> None:
        invalid = set(invalid_keys)
        completed_set.difference_update(invalid)
        for key in invalid:
            if key in outcomes and outcomes[key].status is not TestOutcomeStatus.FAILED:
                outcomes.pop(key)
        marker = markers.load(bound.identity)
        if marker is not None:
            markers.completion_order = [
                key for key in markers.completion_order if key not in invalid
            ]
            markers.last_report = make_report()
            markers.save(
                PinMarker(
                    bound.identity,
                    tuple(key for key in marker.completed_steps if key not in invalid),
                )
            )

    class Result(_CheckpointResult):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(
                *args,
                passed=passed,
                test_keys={
                    identity: [
                        key
                        for key in keys
                        if key not in passed_set and key not in annotations
                    ]
                    for identity, keys in test_key_by_object.items()
                },
                case_ids={
                    key: name
                    for key, name in zip(test_keys, test_ids, strict=True)
                    if key not in passed_set and key not in annotations
                },
                invalidate_keys=invalidate_keys,
                record=record,
                record_outcome=record_outcome,
                **kwargs,
            )

    if worker_count > 1:
        selected = [
            (test, key)
            for test, key in zip(tests, test_keys, strict=True)
            if key not in passed_set and key not in annotations
        ]

        def worker_outcome(index: int, event: Mapping[str, object]) -> None:
            key = selected[index][1]
            status = TestOutcomeStatus(str(event["status"]))
            identity = event.get("failure_identity")
            record_outcome(
                key,
                status,
                ContentIdentity.parse_uri(str(identity)) if identity else None,
            )
            if status in {TestOutcomeStatus.PASSED, TestOutcomeStatus.SKIPPED}:
                record(key)

        def invalidate(indices: Sequence[int]) -> None:
            invalidate_keys([selected[index][1] for index in indices])

        remaining = ParallelSuite(
            [test for test, _key in selected],
            root=root,
            directory=state_path.parent / "workers",
            workers=worker_count,
            stream=stream,
            verbosity=verbosity,
            outcome=worker_outcome,
            invalidate=invalidate,
            timeout=worker_timeout,
            module_durations=module_durations,
        )

    result = unittest.TextTestRunner(
        stream=stream,
        verbosity=verbosity,
        failfast=True,
        resultclass=Result,
    ).run(remaining)
    for key, outcome in tuple(outcomes.items()):
        if outcome.status is not TestOutcomeStatus.PASSED:
            continue
        markers.clear_successful_annotation(
            bound.identity,
            key,
            context_identity,
            release_evidence=release_evidence,
            now=now,
        )
    report = make_report()
    _write_known_failure_report(report_path, report)
    markers.record_report(report)
    if fresh_test_results is not None:
        # Populate before returning on fail-fast. Outcomes for resumed tests
        # come from repair markers, not this execution, and cannot seed pins.
        fresh_test_results.extend(
            key not in passed_set
            and key in outcomes
            and outcomes[key].status is TestOutcomeStatus.PASSED
            for key in test_keys
        )
    if not result.wasSuccessful():
        return 1
    if annotations:
        print(
            "checkpoint: repair remains non-passing with "
            f"{len(annotations)} known failure(s)",
            file=stream,
        )
        return 1
    markers.reset_repair_progress()
    if passed_set:
        print(
            "checkpoint: repaired Python suite completed; reset and rerun from "
            "test one for release evidence",
            file=stream,
        )
        return 2
    return 0


def _read_module_list(path: Path) -> tuple[str, ...]:
    """Read dotted module names from a newline-delimited text file or JSON list."""
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.strip()
    if not stripped:
        return ()
    raw_items: list[object]
    if stripped.startswith("["):
        parsed = json.loads(stripped)
        if not isinstance(parsed, list):
            raise ValueError(f"module list file {path} JSON root must be a list")
        raw_items = parsed
    else:
        raw_items = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    seen: set[str] = set()
    modules: list[str] = []
    for item in raw_items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"invalid module name in {path}: {item!r}")
        name = item.strip()
        if name not in seen:
            seen.add(name)
            modules.append(name)
    return tuple(modules)


def _discover_module_names(
    root: Path, start_directory: str, pattern: str
) -> tuple[str, ...]:
    """Discover dotted module names matching ``unittest.TestLoader.discover``."""
    resolved_root = root.resolve()
    start = Path(start_directory)
    start_path = (
        start.resolve() if start.is_absolute() else (resolved_root / start).resolve()
    )
    if not start_path.is_dir():
        return ()
    found: list[str] = []

    def walk(directory: Path) -> None:
        for entry in sorted(directory.iterdir()):
            if (
                entry.is_file()
                and entry.suffix == ".py"
                and fnmatch.fnmatchcase(entry.name, pattern)
            ):
                relative = entry.relative_to(resolved_root).with_suffix("")
                found.append(".".join(relative.parts))
            elif (
                entry.is_dir()
                and not entry.name.startswith((".", "__"))
                and (entry / "__init__.py").is_file()
            ):
                walk(entry)

    walk(start_path)
    return tuple(sorted(found))


def _module_is_excluded(
    module: str,
    *,
    exclude_modules: frozenset[str],
    exclude_patterns: Sequence[str],
    exclude_prefixes: Sequence[str],
) -> bool:
    basename = module.rsplit(".", 1)[-1]
    if module in exclude_modules or basename in exclude_modules:
        return True
    if any(
        fnmatch.fnmatchcase(module, pat) or fnmatch.fnmatchcase(basename, pat)
        for pat in exclude_patterns
    ):
        return True
    return any(
        module.startswith(prefix) or basename.startswith(prefix)
        for prefix in exclude_prefixes
    )


def select_unittest_modules(
    root: Path,
    *,
    start_directory: str = "tests",
    pattern: str = "test*.py",
    modules_file: Path | None = None,
    exclude_modules_file: Path | None = None,
    exclude_patterns: Sequence[str] = (),
    exclude_prefixes: Sequence[str] = (),
    shard: str | None = None,
    durations: Mapping[str, float] | None = None,
) -> tuple[str, ...]:
    """Resolve the ordered list of dotted unittest module names to execute."""
    from literate_ai.parallel_unittests import (
        parse_shard_spec,
        partition_modules_lpt,
    )

    if modules_file is not None:
        candidates = _read_module_list(modules_file)
    else:
        candidates = _discover_module_names(root, start_directory, pattern)

    excluded = (
        frozenset(_read_module_list(exclude_modules_file))
        if exclude_modules_file is not None
        else frozenset()
    )
    if excluded or exclude_patterns or exclude_prefixes:
        candidates = tuple(
            module
            for module in candidates
            if not _module_is_excluded(
                module,
                exclude_modules=excluded,
                exclude_patterns=exclude_patterns,
                exclude_prefixes=exclude_prefixes,
            )
        )

    if not candidates:
        raise ValueError("unittest selection matched no test modules before sharding")
    if shard is not None:
        index, total = parse_shard_spec(shard)
        partitions = partition_modules_lpt(candidates, total, durations=durations)
        return partitions[index - 1]
    return candidates


@contextmanager
def _unittest_import_path(root: Path) -> Iterator[None]:
    resolved = str(root.resolve())
    inserted = resolved not in sys.path
    if inserted:
        sys.path.insert(0, resolved)
    try:
        yield
    finally:
        if inserted and resolved in sys.path:
            sys.path.remove(resolved)


def _check_selected_test_origins(root: Path, module: str) -> None:
    # loadTestsFromName can otherwise silently reuse a cached module from a
    # different checkout (unittest.discover would reject the wrong origin).
    parts = module.split(".")
    for count in range(1, len(parts) + 1):
        name = ".".join(parts[:count])
        loaded = sys.modules.get(name)
        if loaded is None:
            continue
        expected = root.joinpath(*parts[:count])
        if getattr(loaded, "__path__", None) is not None:
            paths = {Path(path).resolve() for path in loaded.__path__}
            matches = paths == {expected.resolve()}
        else:
            file = getattr(loaded, "__file__", None)
            matches = (
                file is not None
                and Path(file).resolve() == expected.with_suffix(".py").resolve()
            )
        if not matches:
            raise ImportError(
                f"selected test module {name!r} is not imported from {root}"
            )


def _load_modules_suite(
    root: Path, modules: Sequence[str], *, test_origins: list[str] | None = None
) -> unittest.TestSuite:
    with _unittest_import_path(root):
        loader = unittest.TestLoader()
        suite = unittest.TestSuite()
        for module in modules:
            _check_selected_test_origins(root, module)
            module_suite = loader.loadTestsFromName(module)
            if test_origins is not None:
                test_origins.extend([module] * module_suite.countTestCases())
            suite.addTests(module_suite)
            _check_selected_test_origins(root, module)
        return suite


def discover_and_run_unittests(
    *,
    state_path: Path,
    start_directory: str = "tests",
    pattern: str = "test*.py",
    top_level_directory: Path | None = None,
    stream: TextIO = sys.stderr,
    verbosity: int = 1,
    pin: Pin | None = None,
    dispatch: PinDispatchService | None = None,
    context_identity: ContentIdentity | None = None,
    release_evidence: bool = False,
    report_path: Path | None = None,
    workers: str | int = 1,
    worker_timeout: float = 3600,
    modules_file: Path | None = None,
    exclude_modules_file: Path | None = None,
    exclude_patterns: Sequence[str] = (),
    exclude_prefixes: Sequence[str] = (),
    shard: str | None = None,
    durations_path: Path | None = None,
    pin_cache_path: Path | None = None,
    no_pin_cache: bool = False,
    pin_cache_write_only: bool = False,
) -> int:
    from literate_ai.parallel_unittests import load_module_durations

    root = top_level_directory or Path.cwd()
    module_durations = (
        load_module_durations(durations_path) if durations_path is not None else None
    )
    # Release qualification neither consumes nor updates the feedback cache,
    # including when a developer's shell has a cache path configured.
    disable_cache = (
        no_pin_cache
        or release_evidence
        or os.environ.get("LITAI_TEST_NO_CACHE") == "1"
        or os.environ.get("LITAI_RELEASE_GATE") == "1"
    )
    resolved_pin_cache: Path | None = None
    if not disable_cache:
        if pin_cache_path is not None:
            resolved_pin_cache = Path(pin_cache_path)
        elif os.environ.get("LITAI_TEST_PIN_CACHE"):
            resolved_pin_cache = Path(os.environ["LITAI_TEST_PIN_CACHE"])

    allow_pin_skip = resolved_pin_cache is not None and not pin_cache_write_only

    use_filtered_selection = any(
        (
            modules_file is not None,
            exclude_modules_file is not None,
            bool(exclude_patterns),
            bool(exclude_prefixes),
            shard is not None,
            resolved_pin_cache is not None,
        )
    )
    executed_modules: tuple[str, ...] = ()
    computed_pins: dict[str, str] = {}
    test_origins: list[str] = []
    fresh_test_results: list[bool] = []
    with _unittest_import_path(root):
        if use_filtered_selection:
            selected_modules = select_unittest_modules(
                root,
                start_directory=start_directory,
                pattern=pattern,
                modules_file=modules_file,
                exclude_modules_file=exclude_modules_file,
                exclude_patterns=exclude_patterns,
                exclude_prefixes=exclude_prefixes,
                shard=shard,
                durations=module_durations,
            )
            if not selected_modules and shard is not None:
                print(
                    f"checkpoint: shard {shard} has 0 assigned test module(s); "
                    "skipping",
                    file=stream,
                )
                return 0
            if resolved_pin_cache is not None and selected_modules:
                from literate_ai.test_impact import (
                    DependencyChainImpactAnalyzer,
                    TestPinCache,
                )

                analyzer = DependencyChainImpactAnalyzer(root)
                pins = analyzer.compute_pins_for_modules(selected_modules)
                computed_pins = {mod: item.pin_digest for mod, item in pins.items()}
                if allow_pin_skip:
                    cache = TestPinCache.load(resolved_pin_cache)
                    if cache.corrupt:
                        print(
                            "checkpoint: pin cache is corrupt; failing closed and "
                            f"running all {len(selected_modules)} module(s)",
                            file=stream,
                        )
                        modules_to_run = selected_modules
                    else:
                        hits = [
                            mod
                            for mod in selected_modules
                            if cache.is_hit(mod, computed_pins[mod])
                        ]
                        modules_to_run = tuple(
                            mod
                            for mod in selected_modules
                            if not cache.is_hit(mod, computed_pins[mod])
                        )
                        print(
                            f"checkpoint: pin cache hit {len(hits)}/"
                            f"{len(selected_modules)} module(s); "
                            f"running {len(modules_to_run)} module(s)",
                            file=stream,
                        )
                    if not modules_to_run:
                        return 0
                    selected_modules = modules_to_run
            executed_modules = selected_modules
            suite = _load_modules_suite(
                root,
                selected_modules,
                test_origins=test_origins if resolved_pin_cache is not None else None,
            )
        else:
            suite = unittest.defaultTestLoader.discover(
                start_directory,
                pattern=pattern,
                top_level_dir=root,
            )
        started = time.monotonic()
        returncode = run_unittest_suite(
            suite,
            state_path=state_path,
            stream=stream,
            verbosity=verbosity,
            pin=pin,
            dispatch=dispatch,
            project_root=root,
            context_identity=context_identity,
            release_evidence=release_evidence,
            report_path=report_path,
            workers=workers,
            worker_timeout=worker_timeout,
            module_durations=module_durations,
            fresh=resolved_pin_cache is not None and pin_cache_write_only,
            fresh_test_results=(
                fresh_test_results if resolved_pin_cache is not None else None
            ),
        )
    if (
        resolved_pin_cache is not None
        and executed_modules
        and (fresh_test_results or returncode != 0)
    ):
        from literate_ai.test_impact import TestPinCache

        # The suite can exit successfully with skips or empty module suites.
        # Only cache modules with at least one case and all fresh case passes.
        passed_modules: dict[str, bool] = {}
        for mod, passed in zip(test_origins, fresh_test_results, strict=True):
            passed_modules[mod] = passed_modules.get(mod, True) and passed
        cache = TestPinCache.load(resolved_pin_cache)
        for mod in executed_modules:
            if not passed_modules.get(mod):
                cache.entries.pop(mod, None)
        per_module_avg = (time.monotonic() - started) / len(executed_modules)
        cache.record_passes(
            {
                mod: computed_pins[mod]
                for mod, passed in passed_modules.items()
                if passed
            },
            durations={mod: per_module_avg for mod in executed_modules},
        )
        cache.save()
        if returncode != 0:
            print(
                f"checkpoint: saved {sum(passed_modules.values())}/"
                f"{len(executed_modules)} verified passing module pin(s) "
                "to pin cache after partial failure",
                file=stream,
            )
    return returncode


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    python = commands.add_parser("python", help="run checkpointed unittest discovery")
    python.add_argument("--state", type=Path, required=True)
    python.add_argument("--start-directory", default="tests")
    python.add_argument("--pattern", default="test*.py")
    python.add_argument(
        "--modules-file",
        type=Path,
        help="run only the explicit dotted module names listed in this file",
    )
    python.add_argument(
        "--exclude-modules-file",
        type=Path,
        help="exclude dotted module names listed in this file",
    )
    python.add_argument(
        "--exclude-pattern",
        action="append",
        default=[],
        help=(
            "fnmatch glob pattern of module names or basenames to exclude (repeatable)"
        ),
    )
    python.add_argument(
        "--exclude-prefix",
        action="append",
        default=[],
        help="module name or basename prefix to exclude (repeatable)",
    )
    python.add_argument(
        "--shard",
        help="1-indexed LPT duration-balanced shard slice '<index>/<total>' (e.g. 1/4)",
    )
    python.add_argument(
        "--durations-path",
        type=Path,
        help=(
            "prior module-timing.ndjson or JSON duration map for LPT sharding and "
            "longest-first scheduling"
        ),
    )
    python.add_argument("--verbosity", type=int, default=1)
    python.add_argument(
        "--workers", default=os.environ.get("PYTHON_TEST_WORKERS", "auto")
    )
    python.add_argument("--worker-timeout", type=float, default=3600)
    python.add_argument("--context-identity")
    python.add_argument("--report", type=Path)
    python.add_argument(
        "--release-evidence",
        action="store_true",
        help="run from test one and do not reuse known-failure annotations",
    )
    python.add_argument(
        "--pin-cache-path",
        type=Path,
        default=None,
        help=(
            "optional upstream dependency-closure pin cache JSON path to skip "
            "verified unchanged test modules and record new passes"
        ),
    )
    python.add_argument(
        "--no-pin-cache",
        action="store_true",
        help="disable upstream dependency-closure pin cache reading and writing",
    )
    python.add_argument(
        "--pin-cache-write-only",
        action="store_true",
        help=(
            "execute all selected test modules fresh without skipping while "
            "recording verified passes into --pin-cache-path"
        ),
    )
    gates = commands.add_parser("gates", help="run checkpointed Make targets")
    gates.add_argument("--state", type=Path, required=True)
    gates.add_argument("--suite", default="release-check")
    gates.add_argument("--make", default=os.environ.get("MAKE", "make"))
    gates.add_argument("--reset", action="store_true")
    gates.add_argument("gates", nargs="*")
    return parser


def _make_will_execute(environment: Mapping[str, str]) -> bool:
    """Recursive Make invokes recipes even in modes that do not run their gates."""
    for name in ("MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS"):
        for option in shlex.split(environment.get(name, "")):
            if option == "--" or ("=" in option and not option.startswith("--")):
                break  # Variable assignments are not Make options.
            if option in {
                "--just-print",
                "--dry-run",
                "--recon",
                "--question",
                "--touch",
            }:
                return False
            short = option.lstrip("-")
            if (
                not option.startswith("--")
                and short.isalpha()
                and set(short) & set("nqt")
            ):
                return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    state_path = arguments.state.resolve()
    if arguments.command == "python":
        try:
            context_identity = (
                None
                if arguments.context_identity is None
                else ContentIdentity.parse_uri(arguments.context_identity)
            )
        except ValueError as exc:
            raise SystemExit("--context-identity must be a sha256 identity") from exc
        return discover_and_run_unittests(
            state_path=state_path,
            start_directory=arguments.start_directory,
            pattern=arguments.pattern,
            verbosity=arguments.verbosity,
            context_identity=context_identity,
            release_evidence=arguments.release_evidence,
            report_path=arguments.report,
            workers=arguments.workers,
            worker_timeout=arguments.worker_timeout,
            modules_file=arguments.modules_file,
            exclude_modules_file=arguments.exclude_modules_file,
            exclude_patterns=tuple(arguments.exclude_pattern),
            exclude_prefixes=tuple(arguments.exclude_prefix),
            shard=arguments.shard,
            durations_path=arguments.durations_path,
            pin_cache_path=arguments.pin_cache_path,
            no_pin_cache=arguments.no_pin_cache,
            pin_cache_write_only=arguments.pin_cache_write_only,
        )
    if not _make_will_execute(os.environ):
        print(
            "checkpoint: Make preview/query/touch mode; no gates or evidence recorded"
        )
        return 0
    if arguments.reset:
        reset_checkpoint(state_path)
        print(f"checkpoint: reset {state_path}")
        return 0
    if not arguments.gates:
        raise SystemExit("at least one gate is required unless --reset is used")

    project_root = Path.cwd()
    evidence_run = attach_run(project_root)
    owns_evidence_run = evidence_run is None
    if owns_evidence_run:
        evidence_run = open_run(project_root, operation="release.gates")
    if evidence_run is not None:
        report_progress(f"Release evidence root: {evidence_run.root}")

    def run_make(gate: str, *, evidence_node: EvidenceNode | None = None) -> int:
        if evidence_run is None:
            return subprocess.run(
                [arguments.make, "--no-print-directory", gate], check=False
            ).returncode
        completed = record_subprocess(
            [arguments.make, "--no-print-directory", gate],
            cwd=project_root,
            run=evidence_run,
            parent=evidence_node.node_id if evidence_node is not None else None,
            path=f"release/gate/{arguments.suite}/{gate}",
            operation="release.gate",
            node=evidence_node,
            tee=True,
        )
        return completed.returncode

    evidence_context = (
        evidence_run.node("release", operation="release.gates")
        if evidence_run is not None
        else None
    )
    state = "failed"
    result = 1
    try:
        if evidence_context is None:
            result = run_gates(
                suite=arguments.suite,
                gates=arguments.gates,
                state_path=state_path,
                runner=run_make,
                project_root=project_root,
            )
        else:
            with evidence_context as node:
                evidence_node = node if isinstance(node, EvidenceNode) else None
                result = run_gates(
                    suite=arguments.suite,
                    gates=arguments.gates,
                    state_path=state_path,
                    runner=run_make,
                    evidence_run=evidence_run,
                    evidence_parent=(
                        evidence_node.node_id if evidence_node is not None else None
                    ),
                    project_root=project_root,
                )
                if result != 0 and isinstance(evidence_node, EvidenceNode):
                    evidence_node.fail(
                        f"subprocess.exit: release gate exited with status {result}"
                    )
        state = "passed" if result == 0 else "failed"
        return result
    finally:
        if evidence_run is not None and owns_evidence_run:
            evidence_run.close(state)


if __name__ == "__main__":
    raise SystemExit(main())
