"""Bounded direct-argv stdio JSON-RPC / MCP transport for native IPC @3 contracts.

Launches the selected executable directly (never a shell or terminal) under the
canonical process-tree owner, drains bounded stdout/stderr continuously, enforces
strict newline-delimited UTF-8 JSON-RPC 2.0 framing and pinned MCP protocol
versioning, checks semantic expected values, and verifies complete process-tree
cleanup and filesystem custody before returning an observation.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from literate_ai.adapters._processes import (
    ProcessTreeOwnership,
    create_process_tree_ownership,
    terminate_process_tree,
)
from literate_ai.adapters._stdio_oracle import (
    StdioMcpDescriptionProbe,
    StdioRpcCallCase,
    canonical_mcp_served_surface,
    strict_loads_json_frame,
)
from literate_ai.adapters.ipc_surface_acceptance import (
    IpcRequestCaseObservation,
    IpcSurfaceAcceptanceError,
    IpcSurfaceObservation,
    IpcSurfaceProbe,
)
from literate_ai.contracts import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)


def _sha256_uri(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _id_key(value: Any) -> tuple[str, Any]:
    return (type(value).__name__, value)


def _refuse(code: str, message: str) -> None:
    raise IpcSurfaceAcceptanceError(code, message)


def _remaining(deadline: float, maximum: float, *, phase: str) -> float:
    remaining = min(maximum, deadline - time.monotonic())
    if remaining <= 0:
        _refuse(
            "ipc_surface_acceptance.stdio_timeout",
            f"stdio MCP {phase} exceeded its time budget",
        )
    return remaining


def _directory_tree_identity(root: Path, *, max_entries: int = 10_000) -> str:
    """Compute a deterministic digest of files/dirs/symlinks under root."""
    entries: list[dict[str, Any]] = []
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        for name in dirnames:
            count += 1
            if count > max_entries:
                _refuse(
                    "ipc_surface_acceptance.stdio_filesystem_bound",
                    "working directory exceeded entry bound during stdio acceptance",
                )
            full = Path(dirpath) / name
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if full.is_symlink():
                entries.append(
                    {"path": rel, "kind": "symlink", "target": os.readlink(full)}
                )
            else:
                entries.append({"path": rel, "kind": "dir"})
        for name in filenames:
            count += 1
            if count > max_entries:
                _refuse(
                    "ipc_surface_acceptance.stdio_filesystem_bound",
                    "working directory exceeded entry bound during stdio acceptance",
                )
            full = Path(dirpath) / name
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if full.is_symlink():
                entries.append(
                    {"path": rel, "kind": "symlink", "target": os.readlink(full)}
                )
            else:
                digest = hashlib.sha256(full.read_bytes()).hexdigest()
                entries.append({"path": rel, "kind": "file", "sha256": digest})
    return canonical_identity(
        {"schema": "literate-ai/stdio-cwd-snapshot@1", "entries": entries}
    ).uri


@dataclass(frozen=True, slots=True)
class StdioProcessTranscript:
    """Bounded verifiable evidence captured from one stdio execution."""

    stdin_identity: str
    stdout_identity: str
    stderr_identity: str
    transcript_identity: str
    cwd_before_identity: str
    cwd_after_identity: str
    exit_code: int
    cleanup_verified: bool
    messages_sent: int
    messages_received: int
    stderr_bytes: int

    def to_document(self) -> dict[str, Any]:
        return {
            "schema": "literate-ai/stdio-process-transcript@1",
            "stdin_identity": self.stdin_identity,
            "stdout_identity": self.stdout_identity,
            "stderr_identity": self.stderr_identity,
            "transcript_identity": self.transcript_identity,
            "cwd_before_identity": self.cwd_before_identity,
            "cwd_after_identity": self.cwd_after_identity,
            "exit_code": self.exit_code,
            "cleanup_verified": self.cleanup_verified,
            "messages_sent": self.messages_sent,
            "messages_received": self.messages_received,
            "stderr_bytes": self.stderr_bytes,
        }


class _BoundedStdoutReader:
    """Drains stdout continuously into line frames while enforcing hard bounds."""

    def __init__(self, stream: Any, *, max_frame_bytes: int, max_total_bytes: int):
        self._stream = stream
        self._max_frame_bytes = max_frame_bytes
        self._max_total_bytes = max_total_bytes
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._hasher = hashlib.sha256()
        self._total_bytes = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @property
    def digest_uri(self) -> str:
        return f"sha256:{self._hasher.hexdigest()}"

    def _run(self) -> None:
        buf = bytearray()
        overflow_code: str | None = None
        try:
            while True:
                chunk = (
                    self._stream.read1(4096)
                    if hasattr(self._stream, "read1")
                    else self._stream.read(4096)
                )
                if not chunk:
                    if buf and overflow_code is None:
                        self._queue.put(("eof_partial", bytes(buf)))
                    self._queue.put(("eof", None))
                    return
                self._total_bytes += len(chunk)
                self._hasher.update(chunk)
                if overflow_code is not None:
                    # Keep draining so the child cannot deadlock on a full pipe.
                    continue
                if self._total_bytes > self._max_total_bytes:
                    overflow_code = "ipc_surface_acceptance.stdio_stdout_limit_exceeded"
                    self._queue.put(("error", overflow_code))
                    buf.clear()
                    continue
                start = 0
                while True:
                    nl = chunk.find(b"\n", start)
                    if nl == -1:
                        buf.extend(chunk[start:])
                        if len(buf) > self._max_frame_bytes:
                            overflow_code = (
                                "ipc_surface_acceptance.stdio_oversized_frame"
                            )
                            self._queue.put(("error", overflow_code))
                            buf.clear()
                        break
                    part = chunk[start:nl]
                    if len(buf) + len(part) > self._max_frame_bytes:
                        overflow_code = "ipc_surface_acceptance.stdio_oversized_frame"
                        self._queue.put(("error", overflow_code))
                        buf.clear()
                        break
                    buf.extend(part)
                    frame = bytes(buf)
                    buf.clear()
                    self._queue.put(("frame", frame))
                    start = nl + 1
        except OSError as exc:
            self._queue.put(("error", f"ipc_surface_acceptance.stdio_read_error:{exc}"))
        finally:
            with suppress(OSError):
                self._stream.close()

    def get_event(self, *, timeout: float) -> tuple[str, Any]:
        try:
            return self._queue.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return ("timeout", None)

    def join(self, timeout: float = 2.0) -> None:
        self._thread.join(timeout=timeout)


class _BoundedStderrDrainer:
    """Continuously drains stderr up to a strict byte bound without blocking child."""

    def __init__(self, stream: Any, *, max_bytes: int):
        self._stream = stream
        self._max_bytes = max_bytes
        self._hasher = hashlib.sha256()
        self.total_bytes = 0
        self.overflowed = False
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            while True:
                chunk = (
                    self._stream.read1(4096)
                    if hasattr(self._stream, "read1")
                    else self._stream.read(4096)
                )
                if not chunk:
                    return
                with self._lock:
                    self.total_bytes += len(chunk)
                    if self.total_bytes <= self._max_bytes:
                        self._hasher.update(chunk)
                    else:
                        self.overflowed = True
        except OSError:
            pass
        finally:
            with suppress(OSError):
                self._stream.close()

    def check(self) -> None:
        with self._lock:
            if self.overflowed:
                _refuse(
                    "ipc_surface_acceptance.stdio_stderr_limit_exceeded",
                    f"stdio MCP process exceeded stderr limit ({self._max_bytes})",
                )

    @property
    def digest_uri(self) -> str:
        with self._lock:
            return f"sha256:{self._hasher.hexdigest()}"

    def join(self, timeout: float = 2.0) -> None:
        self._thread.join(timeout=timeout)


def _write_bounded_frame(
    stdin_stream: Any,
    payload: bytes,
    *,
    timeout: float,
    phase: str,
) -> None:
    """Write one newline-terminated frame within a finite timeout (never hangs)."""
    error_box: list[BaseException] = []
    done = threading.Event()

    def _writer() -> None:
        try:
            stdin_stream.write(payload)
            stdin_stream.flush()
        except BaseException as exc:  # noqa: BLE001
            error_box.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=_writer, daemon=True)
    thread.start()
    if not done.wait(timeout=max(0.01, timeout)):
        _refuse(
            "ipc_surface_acceptance.stdio_write_timeout",
            f"stdio MCP {phase} blocked on stdin write beyond deadline",
        )
    if error_box:
        _refuse(
            "ipc_surface_acceptance.stdio_write_failed",
            f"stdio MCP {phase} failed writing to stdin: {error_box[0]}",
        )


def _posix_group_has_live_processes(pgid: int) -> bool:
    if os.name != "posix":
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _wait_for_posix_group_exit(pgid: int, *, timeout: float = 2.0) -> None:
    if os.name != "posix":
        return
    deadline = time.monotonic() + timeout
    while _posix_group_has_live_processes(pgid) and time.monotonic() < deadline:
        time.sleep(0.02)


def _wait_for_descendants_exit(
    pgid: int,
    ownership: ProcessTreeOwnership,
    *,
    parent_pid: int | None = None,
    timeout: float = 5.0,
) -> None:
    """Wait until terminated POSIX process-group or Windows Job descendants exit.

    On Windows, TerminateJobObject completes asynchronously while the kernel
    still holds the terminated process's current working directory handle.
    Waiting for the Job Object to drain prevents transient WinError 32
    sharing violations when callers immediately clean up `cwd`.
    """

    deadline = time.monotonic() + timeout
    while (
        _posix_group_has_live_processes(pgid)
        or ownership.has_live_processes(exclude_pid=parent_pid)
    ) and time.monotonic() < deadline:
        time.sleep(0.02)


def _has_live_descendants(
    pgid: int,
    ownership: ProcessTreeOwnership,
    *,
    parent_pid: int | None = None,
    settle_seconds: float = 0.0,
) -> bool:
    """Report whether descendants remain live after the root process exited.

    On Windows, NT kernel rundown of the exited root or its transient console
    host (`conhost.exe`) can keep the Job Object non-empty briefly after
    `process.wait()` returns. Polling up to `settle_seconds` avoids false
    positives while adding zero latency on a clean exit.
    """

    def _live_now() -> bool:
        return _posix_group_has_live_processes(pgid) or ownership.has_live_processes(
            exclude_pid=parent_pid
        )

    if not _live_now():
        return False
    if settle_seconds <= 0:
        return True
    deadline = time.monotonic() + settle_seconds
    while time.monotonic() < deadline:
        time.sleep(0.02)
        if not _live_now():
            return False
    return _live_now()


class StdioIpcSurfaceProbe(IpcSurfaceProbe):
    """Direct-argv stdio JSON-RPC / MCP adapter for IPC @3 contracts."""

    def __init__(
        self,
        *,
        argv: Sequence[str] | None = None,
        cwd: Path | None = None,
        environment: Mapping[str, str] | None = None,
        check_cwd_unchanged: bool = True,
    ) -> None:
        self._argv = tuple(argv) if argv is not None else None
        self._cwd = cwd
        self._environment = dict(environment) if environment is not None else None
        self._check_cwd_unchanged = check_cwd_unchanged
        self._identity = canonical_identity(
            {
                "adapter": "literate-ai/native-stdio-mcp-probe@1",
                "protocol_versions": ["2025-11-25"],
            }
        )

    @property
    def tool_identity(self) -> ContentIdentity:
        return self._identity

    def is_ready(self, base_url: str, contract: Any, *, timeout_seconds: float) -> bool:
        # Stdio surfaces have no network listener; readiness is established by
        # the bounded MCP initialize handshake inside observe_command.
        if (
            type(timeout_seconds) not in (int, float)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            _refuse(
                "ipc_surface_acceptance.stdio_refused",
                "readiness requires a positive finite budget",
            )
        self._validate_contract(contract)
        return True

    def observe(self, base_url: str, contract: Any) -> IpcSurfaceObservation:
        return self.observe_with_timeout(
            base_url, contract, timeout_seconds=contract.process_timeout_seconds
        )

    def observe_with_timeout(
        self, base_url: str, contract: Any, *, timeout_seconds: float
    ) -> IpcSurfaceObservation:
        if self._argv is None or self._cwd is None or self._environment is None:
            _refuse(
                "ipc_surface_acceptance.stdio_refused",
                "StdioIpcSurfaceProbe requires direct argv, cwd, and environment",
            )
        return self.observe_command(
            self._argv,
            cwd=self._cwd,
            environment=self._environment,
            contract=contract,
            timeout_seconds=timeout_seconds,
        )

    @staticmethod
    def _validate_contract(contract: Any) -> StdioMcpDescriptionProbe:
        if (
            contract.protocol != "mcp"
            or not isinstance(contract.description_probe, StdioMcpDescriptionProbe)
            or not contract.request_cases
            or any(
                not isinstance(case, StdioRpcCallCase)
                for case in contract.request_cases
            )
        ):
            _refuse(
                "ipc_surface_acceptance.stdio_refused",
                "native stdio transport requires an IPC @3 mcp contract",
            )
        return contract.description_probe

    def observe_command(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        environment: Mapping[str, str],
        contract: Any,
        timeout_seconds: float | None = None,
    ) -> IpcSurfaceObservation:
        """Launch direct argv and execute the complete bounded MCP stdio session."""
        probe = self._validate_contract(contract)
        command = tuple(argv)
        if not command or any(
            not isinstance(part, str) or not part or "\x00" in part for part in command
        ):
            _refuse(
                "ipc_surface_acceptance.stdio_refused",
                "stdio command must be a nonempty direct argv sequence",
            )
        total_budget = (
            contract.process_timeout_seconds
            if timeout_seconds is None
            else min(timeout_seconds, contract.process_timeout_seconds)
        )
        if (
            type(total_budget) not in (int, float)
            or not math.isfinite(total_budget)
            or total_budget <= 0
        ):
            _refuse(
                "ipc_surface_acceptance.stdio_refused",
                "stdio observation requires a positive finite time budget",
            )
        if not isinstance(cwd, Path) or not cwd.is_dir():
            _refuse(
                "ipc_surface_acceptance.stdio_refused",
                "stdio working directory must exist",
            )

        cwd_before = (
            _directory_tree_identity(cwd) if self._check_cwd_unchanged else "unchecked"
        )
        child_env = dict(environment)
        started = time.monotonic()
        total_deadline = started + total_budget
        startup_deadline = min(
            total_deadline, started + contract.startup_timeout_seconds
        )

        ownership = create_process_tree_ownership()
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=child_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                **ownership.popen_options,
            )
        except OSError as exc:
            ownership.release()
            _refuse(
                "ipc_surface_acceptance.stdio_launch_failed",
                f"stdio MCP executable could not launch: {exc}",
            )
        assert process.stdin is not None
        assert process.stdout is not None
        assert process.stderr is not None
        ownership.bind(process.pid)
        pgid = process.pid

        stdout_reader = _BoundedStdoutReader(
            process.stdout,
            max_frame_bytes=probe.max_frame_bytes,
            max_total_bytes=contract.stdout_limit_bytes,
        )
        stderr_drainer = _BoundedStderrDrainer(
            process.stderr, max_bytes=contract.stderr_limit_bytes
        )
        stdin_hasher = hashlib.sha256()
        transcript_events: list[dict[str, Any]] = []
        messages_sent = 0
        messages_received = 0
        answered_ids: set[tuple[str, Any]] = set()
        cleanup_verified = False
        exit_code: int | None = None

        def send_json(
            message: dict[str, Any], *, step_deadline: float, phase: str
        ) -> None:
            nonlocal messages_sent
            messages_sent += 1
            if messages_sent > probe.max_messages_sent:
                _refuse(
                    "ipc_surface_acceptance.stdio_message_limit",
                    "exceeded max_messages_sent",
                )
            encoded = (
                json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode(
                    "utf-8"
                )
                + b"\n"
            )
            if len(encoded) - 1 > probe.max_frame_bytes:
                _refuse(
                    "ipc_surface_acceptance.stdio_oversized_frame",
                    f"outbound {phase} frame exceeds max_frame_bytes",
                )
            stdin_hasher.update(encoded)
            transcript_events.append(
                {"dir": "send", "phase": phase, "sha256": _sha256_uri(encoded)}
            )
            _write_bounded_frame(
                process.stdin,
                encoded,
                timeout=_remaining(step_deadline, total_budget, phase=phase),
                phase=phase,
            )

        def send_raw(line: str, *, step_deadline: float, phase: str) -> None:
            nonlocal messages_sent
            messages_sent += 1
            if messages_sent > probe.max_messages_sent:
                _refuse(
                    "ipc_surface_acceptance.stdio_message_limit",
                    "exceeded max_messages_sent",
                )
            encoded = line.encode("utf-8") + b"\n"
            if len(encoded) - 1 > probe.max_frame_bytes:
                _refuse(
                    "ipc_surface_acceptance.stdio_oversized_frame",
                    f"outbound {phase} raw frame exceeds max_frame_bytes",
                )
            stdin_hasher.update(encoded)
            transcript_events.append(
                {"dir": "send_raw", "phase": phase, "sha256": _sha256_uri(encoded)}
            )
            _write_bounded_frame(
                process.stdin,
                encoded,
                timeout=_remaining(step_deadline, total_budget, phase=phase),
                phase=phase,
            )

        def read_correlated_response(
            expected_id: int | str | None,
            *,
            step_deadline: float,
            permitted_notifications: frozenset[str],
            phase: str,
        ) -> tuple[dict[str, Any], bytes]:
            nonlocal messages_received
            while True:
                stderr_drainer.check()
                wait_for = _remaining(step_deadline, total_budget, phase=phase)
                kind, payload = stdout_reader.get_event(timeout=wait_for)
                stderr_drainer.check()
                if kind == "timeout":
                    _refuse(
                        "ipc_surface_acceptance.stdio_timeout",
                        f"stdio MCP {phase} timed out awaiting response",
                    )
                if kind == "error":
                    code = str(payload)
                    if not code.startswith("ipc_surface_acceptance."):
                        code = "ipc_surface_acceptance.stdio_framing_error"
                    _refuse(code, f"stdio MCP {phase} stream error: {payload}")
                if kind == "eof_partial":
                    _refuse(
                        "ipc_surface_acceptance.stdio_framing_error",
                        f"stdio MCP {phase} received unterminated stdout frame "
                        "before EOF",
                    )
                if kind == "eof":
                    _refuse(
                        "ipc_surface_acceptance.stdio_premature_eof",
                        f"stdio MCP {phase} closed stdout before responding",
                    )
                assert kind == "frame"
                raw_frame: bytes = payload
                messages_received += 1
                if messages_received > probe.max_messages_received:
                    _refuse(
                        "ipc_surface_acceptance.stdio_message_limit",
                        "exceeded max_messages_received",
                    )
                transcript_events.append(
                    {"dir": "recv", "phase": phase, "sha256": _sha256_uri(raw_frame)}
                )
                try:
                    decoded = strict_loads_json_frame(
                        raw_frame,
                        max_frame_bytes=probe.max_frame_bytes,
                        max_nesting_depth=probe.max_nesting_depth,
                        max_collection_items=probe.max_collection_items,
                    )
                except ValueError as exc:
                    reason = str(exc)
                    if reason == "stdio.oversized_frame":
                        _refuse(
                            "ipc_surface_acceptance.stdio_oversized_frame",
                            f"stdio MCP {phase} response exceeded max_frame_bytes",
                        )
                    if reason == "stdio.duplicate_json_key":
                        _refuse(
                            "ipc_surface_acceptance.stdio_duplicate_key",
                            f"stdio MCP {phase} response contained duplicate JSON keys",
                        )
                    _refuse(
                        "ipc_surface_acceptance.stdio_framing_error",
                        f"stdio MCP {phase} emitted invalid protocol frame ({reason})",
                    )
                if not isinstance(decoded, dict) or decoded.get("jsonrpc") != "2.0":
                    _refuse(
                        "ipc_surface_acceptance.stdio_protocol_error",
                        f"stdio MCP {phase} frame is not a JSON-RPC 2.0 object",
                    )
                # Server-initiated notification (no "id", has "method")
                if "id" not in decoded and "method" in decoded:
                    notif_method = decoded.get("method")
                    if (
                        not isinstance(notif_method, str)
                        or notif_method not in permitted_notifications
                    ):
                        _refuse(
                            "ipc_surface_acceptance.stdio_unapproved_notification",
                            f"stdio MCP {phase} emitted unapproved notification "
                            f"{notif_method!r}",
                        )
                    continue
                if "id" not in decoded:
                    _refuse(
                        "ipc_surface_acceptance.stdio_protocol_error",
                        f"stdio MCP {phase} response missing JSON-RPC id",
                    )
                resp_id = decoded["id"]
                if resp_id is not None and (type(resp_id) not in (int, str)):
                    _refuse(
                        "ipc_surface_acceptance.stdio_protocol_error",
                        f"stdio MCP {phase} response has invalid JSON-RPC id type",
                    )
                if resp_id is not None:
                    id_token = _id_key(resp_id)
                    if id_token in answered_ids:
                        _refuse(
                            "ipc_surface_acceptance.stdio_duplicate_id",
                            f"stdio MCP {phase} repeated JSON-RPC response id "
                            f"{resp_id!r}",
                        )
                    answered_ids.add(id_token)
                if _id_key(resp_id) != _id_key(expected_id):
                    _refuse(
                        "ipc_surface_acceptance.stdio_unmatched_id",
                        f"stdio MCP {phase} response id {resp_id!r} != expected "
                        f"{expected_id!r}",
                    )
                has_result = "result" in decoded
                has_error = "error" in decoded
                if has_result == has_error:
                    _refuse(
                        "ipc_surface_acceptance.stdio_protocol_error",
                        f"stdio MCP {phase} response must contain exactly one of "
                        "'result' or 'error'",
                    )
                extra_keys = set(decoded) - {"jsonrpc", "id", "result", "error"}
                if extra_keys:
                    _refuse(
                        "ipc_surface_acceptance.stdio_protocol_error",
                        f"stdio MCP {phase} response contains extra top-level keys: "
                        f"{sorted(extra_keys)}",
                    )
                return decoded, raw_frame

        base_notifs = frozenset(probe.permitted_notifications)
        try:
            # 1. MCP initialize handshake
            init_deadline = min(
                startup_deadline, time.monotonic() + probe.timeout_seconds
            )
            send_json(
                {
                    "jsonrpc": "2.0",
                    "id": probe.initialize_request_id,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": probe.protocol_version,
                        "capabilities": {},
                        "clientInfo": {
                            "name": probe.client_name,
                            "version": probe.client_version,
                        },
                    },
                },
                step_deadline=init_deadline,
                phase="initialize",
            )
            init_resp, _ = read_correlated_response(
                probe.initialize_request_id,
                step_deadline=init_deadline,
                permitted_notifications=base_notifs,
                phase="initialize",
            )
            if "error" in init_resp:
                _refuse(
                    "ipc_surface_acceptance.stdio_initialize_failed",
                    f"stdio MCP initialize returned error: {init_resp['error']!r}",
                )
            init_result = init_resp["result"]
            if not isinstance(init_result, dict):
                _refuse(
                    "ipc_surface_acceptance.stdio_initialize_failed",
                    "stdio MCP initialize result must be an object",
                )
            if init_result.get("protocolVersion") != probe.protocol_version:
                _refuse(
                    "ipc_surface_acceptance.stdio_protocol_version_mismatch",
                    "stdio MCP server negotiated protocolVersion "
                    f"{init_result.get('protocolVersion')!r}, expected pinned "
                    f"{probe.protocol_version!r}",
                )
            server_caps = init_result.get("capabilities")
            if not isinstance(server_caps, dict):
                _refuse(
                    "ipc_surface_acceptance.stdio_initialize_failed",
                    "stdio MCP initialize result missing capabilities object",
                )
            server_info = init_result.get("serverInfo")
            if probe.expected_server_name is not None:
                if (
                    not isinstance(server_info, dict)
                    or server_info.get("name") != probe.expected_server_name
                ):
                    _refuse(
                        "ipc_surface_acceptance.stdio_server_info_mismatch",
                        "stdio MCP serverInfo.name does not match contract",
                    )
            if probe.expected_server_version is not None:
                if (
                    not isinstance(server_info, dict)
                    or server_info.get("version") != probe.expected_server_version
                ):
                    _refuse(
                        "ipc_surface_acceptance.stdio_server_info_mismatch",
                        "stdio MCP serverInfo.version does not match contract",
                    )
            for cap in probe.expected_capabilities:
                if cap not in server_caps or server_caps[cap] is None:
                    _refuse(
                        "ipc_surface_acceptance.stdio_capability_missing",
                        f"stdio MCP server did not declare expected capability {cap!r}",
                    )

            # 2. Required MCP notifications/initialized
            send_json(
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                step_deadline=min(
                    total_deadline, time.monotonic() + probe.timeout_seconds
                ),
                phase="initialized",
            )

            # 3. Capability-gated surface discovery (never demand undeclared caps)
            discovered_tools: list[dict[str, Any]] | None = None
            discovered_resources: list[dict[str, Any]] | None = None
            disc_id_map = dict(probe.discovery_request_ids)

            if "tools" in probe.expected_capabilities:
                tools_deadline = min(
                    total_deadline, time.monotonic() + probe.timeout_seconds
                )
                send_json(
                    {
                        "jsonrpc": "2.0",
                        "id": disc_id_map["tools"],
                        "method": "tools/list",
                        "params": {},
                    },
                    step_deadline=tools_deadline,
                    phase="discovery:tools",
                )
                tools_resp, _ = read_correlated_response(
                    disc_id_map["tools"],
                    step_deadline=tools_deadline,
                    permitted_notifications=base_notifs,
                    phase="discovery:tools",
                )
                if "error" in tools_resp or not isinstance(
                    tools_resp.get("result"), dict
                ):
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        "stdio MCP tools/list discovery failed",
                    )
                raw_tools = tools_resp["result"].get("tools")
                if not isinstance(raw_tools, list) or any(
                    not isinstance(t, dict) or not isinstance(t.get("name"), str)
                    for t in raw_tools
                ):
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        "stdio MCP tools/list returned invalid tools list",
                    )
                tool_names = [t["name"] for t in raw_tools]
                if len(set(tool_names)) != len(tool_names):
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        "stdio MCP tools/list returned duplicate tool names",
                    )
                missing_tools = set(probe.expected_tools) - set(tool_names)
                if missing_tools:
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        f"stdio MCP tools/list missing declared tools: "
                        f"{sorted(missing_tools)}",
                    )
                discovered_tools = raw_tools

            if "resources" in probe.expected_capabilities:
                res_deadline = min(
                    total_deadline, time.monotonic() + probe.timeout_seconds
                )
                send_json(
                    {
                        "jsonrpc": "2.0",
                        "id": disc_id_map["resources"],
                        "method": "resources/list",
                        "params": {},
                    },
                    step_deadline=res_deadline,
                    phase="discovery:resources",
                )
                res_resp, _ = read_correlated_response(
                    disc_id_map["resources"],
                    step_deadline=res_deadline,
                    permitted_notifications=base_notifs,
                    phase="discovery:resources",
                )
                if "error" in res_resp or not isinstance(res_resp.get("result"), dict):
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        "stdio MCP resources/list discovery failed",
                    )
                raw_resources = res_resp["result"].get("resources")
                if not isinstance(raw_resources, list) or any(
                    not isinstance(r, dict) or not isinstance(r.get("uri"), str)
                    for r in raw_resources
                ):
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        "stdio MCP resources/list returned invalid resources list",
                    )
                res_uris = [r["uri"] for r in raw_resources]
                if len(set(res_uris)) != len(res_uris):
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        "stdio MCP resources/list returned duplicate resource URIs",
                    )
                missing_res = set(probe.expected_resources) - set(res_uris)
                if missing_res:
                    _refuse(
                        "ipc_surface_acceptance.stdio_discovery_failed",
                        f"stdio MCP resources/list missing declared resources: "
                        f"{sorted(missing_res)}",
                    )
                discovered_resources = raw_resources

            served_doc = canonical_mcp_served_surface(
                protocol_version=probe.protocol_version,
                capabilities=probe.expected_capabilities,
                tools=discovered_tools,
                resources=discovered_resources,
            )
            served_bytes = canonical_json_bytes(served_doc)
            served_identity = canonical_identity(served_doc).uri

            # 4. Drive every declared request case in order with semantic checks
            observations: list[IpcRequestCaseObservation] = []
            for index, case in enumerate(contract.request_cases):
                case_deadline = min(
                    total_deadline, time.monotonic() + case.timeout_seconds
                )
                phase = f"case[{index}]:{case.method}"
                if case.raw_request_line is not None:
                    send_raw(
                        case.raw_request_line, step_deadline=case_deadline, phase=phase
                    )
                else:
                    msg: dict[str, Any] = {
                        "jsonrpc": "2.0",
                        "id": case.request_id,
                        "method": case.method,
                    }
                    if case.params is not None:
                        msg["params"] = case.params
                    send_json(msg, step_deadline=case_deadline, phase=phase)
                allowed_notifs = base_notifs | frozenset(case.permitted_notifications)
                resp, raw_resp_bytes = read_correlated_response(
                    case.request_id,
                    step_deadline=case_deadline,
                    permitted_notifications=allowed_notifs,
                    phase=phase,
                )
                validated, detail = self._check_case_response(
                    case, resp, raw_resp_bytes
                )
                observations.append(
                    IpcRequestCaseObservation(
                        case_index=index,
                        validated=validated,
                        response_identity=_sha256_uri(raw_resp_bytes),
                        detail=detail,
                    )
                )

            # 5. Clean EOF shutdown: close stdin, forbid trailing stdout, check exit
            with suppress(OSError):
                process.stdin.close()

            shutdown_deadline = min(
                total_deadline + contract.shutdown_timeout_seconds,
                time.monotonic() + contract.shutdown_timeout_seconds,
            )
            while True:
                stderr_drainer.check()
                rem = shutdown_deadline - time.monotonic()
                if rem <= 0:
                    _refuse(
                        "ipc_surface_acceptance.stdio_shutdown_timeout",
                        "stdio MCP process did not close stdout/exit within "
                        "shutdown_timeout_seconds",
                    )
                kind, payload = stdout_reader.get_event(timeout=min(0.1, rem))
                if kind == "timeout":
                    continue
                if kind == "eof":
                    break
                if kind in {"frame", "eof_partial"}:
                    _refuse(
                        "ipc_surface_acceptance.stdio_trailing_output",
                        "stdio MCP process emitted trailing output after final case",
                    )
                if kind == "error":
                    _refuse(
                        "ipc_surface_acceptance.stdio_framing_error",
                        f"stdio MCP process stream error during shutdown: {payload}",
                    )

            rem = max(0.01, shutdown_deadline - time.monotonic())
            try:
                exit_code = process.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                _refuse(
                    "ipc_surface_acceptance.stdio_shutdown_timeout",
                    "stdio MCP process remained alive after stdin EOF",
                )
            stderr_drainer.join(timeout=1.0)
            stdout_reader.join(timeout=1.0)
            stderr_drainer.check()

            if exit_code != 0:
                _refuse(
                    "ipc_surface_acceptance.stdio_nonzero_exit",
                    f"stdio MCP process exited with non-zero code {exit_code}",
                )

            # Check for orphaned/lingering child processes left in the process group!
            if _has_live_descendants(
                pgid,
                ownership,
                parent_pid=process.pid,
                settle_seconds=1.0,
            ):
                terminate_process_tree(
                    process, environment=child_env, ownership=ownership
                )
                _wait_for_descendants_exit(
                    pgid, ownership, parent_pid=process.pid, timeout=5.0
                )
                _refuse(
                    "ipc_surface_acceptance.stdio_lingering_child_process",
                    "stdio MCP process left lingering child process(es) alive "
                    "after exit",
                )
            cleanup_verified = True
        finally:
            with suppress(OSError):
                process.stdin.close()
            if process.poll() is None or _has_live_descendants(
                pgid,
                ownership,
                parent_pid=process.pid,
                settle_seconds=0.0,
            ):
                terminate_process_tree(
                    process, environment=child_env, ownership=ownership
                )
                with suppress(subprocess.TimeoutExpired, OSError):
                    process.wait(timeout=2.0)
                _wait_for_descendants_exit(
                    pgid, ownership, parent_pid=process.pid, timeout=5.0
                )
            ownership.release()
            stdout_reader.join(timeout=1.0)
            stderr_drainer.join(timeout=1.0)

        if not cleanup_verified or process.poll() is None:
            _refuse(
                "ipc_surface_acceptance.stdio_cleanup_failed",
                "stdio MCP process cleanup could not be verified",
            )

        cwd_after = (
            _directory_tree_identity(cwd) if self._check_cwd_unchanged else "unchecked"
        )
        if self._check_cwd_unchanged and cwd_after != cwd_before:
            _refuse(
                "ipc_surface_acceptance.stdio_filesystem_mutated",
                "stdio MCP process mutated its working directory during acceptance",
            )

        transcript = StdioProcessTranscript(
            stdin_identity=f"sha256:{stdin_hasher.hexdigest()}",
            stdout_identity=stdout_reader.digest_uri,
            stderr_identity=stderr_drainer.digest_uri,
            transcript_identity=canonical_identity(
                {
                    "schema": "literate-ai/stdio-transcript-events@1",
                    "events": transcript_events,
                }
            ).uri,
            cwd_before_identity=cwd_before,
            cwd_after_identity=cwd_after,
            exit_code=exit_code if exit_code is not None else -1,
            cleanup_verified=cleanup_verified,
            messages_sent=messages_sent,
            messages_received=messages_received,
            stderr_bytes=stderr_drainer.total_bytes,
        )
        return IpcSurfaceObservation(
            description_present=True,
            served_description_identity=served_identity,
            request_cases=tuple(observations),
            served_description_bytes=served_bytes,
            protocol_detail=json.dumps(
                transcript.to_document(), separators=(",", ":"), sort_keys=True
            ),
        )

    @staticmethod
    def _check_case_response(
        case: StdioRpcCallCase,
        response: dict[str, Any],
        raw_frame: bytes,
    ) -> tuple[bool, str]:
        if case.comparison == "byte-exact":
            assert case.expected_raw_bytes is not None
            if raw_frame != case.expected_raw_bytes:
                return False, "byte-exact response frame differed from expected bytes"
        if case.expected_kind == "result":
            if "result" not in response:
                return False, f"expected result, got error {response.get('error')!r}"
            if canonical_json_bytes(response["result"]) != canonical_json_bytes(
                case.expected_value
            ):
                return False, "semantic result value did not match expected value"
            return True, ""
        # expected_kind == "error"
        if "error" not in response or not isinstance(response["error"], dict):
            return False, "expected JSON-RPC error object, got result"
        actual_error = response["error"]
        if type(actual_error.get("code")) is not int or not isinstance(
            actual_error.get("message"), str
        ):
            return False, "malformed JSON-RPC error object"
        expected_error = case.expected_value
        for key, expected_val in expected_error.items():
            if key not in actual_error or canonical_json_bytes(
                actual_error[key]
            ) != canonical_json_bytes(expected_val):
                return (
                    False,
                    f"JSON-RPC error field {key!r} did not match expected value",
                )
        return True, ""


__all__ = [
    "StdioIpcSurfaceProbe",
    "StdioProcessTranscript",
]
