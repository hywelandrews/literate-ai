"""Explicit provider lookup, bounded reconciliation, and idempotent release.

The provisioning journal remains the authority. This module never allocates,
discovers an unrecorded worker, or deletes a static registration by name alone.
"""

from __future__ import annotations

import json
import os
import secrets
import stat
import time
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from literate_ai._cache_lock import CacheLockError, exclusive_cache_lock
from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.contracts import ContractValidationError, ExecutionWorkerCatalog
from literate_ai.contracts._validation import contract_fields, string_value
from literate_ai.contracts.execution_dispatch import _identifier
from literate_ai.contracts.identity import canonical_identity
from literate_ai.contracts.worker_provisioning import (
    MAX_RECONCILE_FILES,
    WorkerProvisioner,
)

from .execution_dispatch import ExecutionDispatchAdapterError
from .worker_provisioning import (
    LIMIT,
    admitted,
    invoke,
    operation_path,
    read_private,
    read_record,
    refuse,
    registered_worker,
    validate_response,
    write_private,
)
from .worker_registry import change_registry

REQUEST_SCHEMA = "urn:literate-ai:schema:v1:worker-lease-request"
RESPONSE_SCHEMA = "urn:literate-ai:schema:v1:worker-lease-response"
JOURNAL_SCHEMA = "literate-ai/worker-lease-management@1"
RECONCILIATION_SCHEMA = "literate-ai/worker-lease-reconciliation@1"
MAX_RECONCILE_ENTRIES = 1024
MAX_RECORD_BYTES = 3 * LIMIT
DEFAULT_LOCK_TIMEOUT_SECONDS = 5.0
_RECONCILIATION_ACTIONS = (
    "active",
    "protected",
    "expired",
    "orphaned",
    "reaped",
    "releasing",
    "already_released",
    "retained",
    "skipped",
    "contended",
    "conflict",
    "error",
)
_STRUCTURAL_ERROR_CODES = frozenset(
    {
        "worker.provisioner_invalid_file",
        "worker.provisioner_too_large",
        "worker.provisioner_too_many_leases",
        "worker.provisioner_invalid_state",
    }
)


def _expiry(value):
    string_value(value, "WorkerLeaseResponse.expires_at", max_length=64)
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        refuse("lease_invalid", "Lease expiry must be a UTC timestamp.")
    if not value.endswith("Z") or result.tzinfo != UTC:
        refuse("lease_invalid", "Lease expiry must be a UTC timestamp ending in Z.")
    return result


def _request(value, record):
    request = contract_fields(
        value,
        path="WorkerLeaseRequest",
        schema_uri=REQUEST_SCHEMA,
        required=frozenset(
            {
                "operation",
                "nonce",
                "provision_request_identity",
                "request_id",
                "worker_id",
                "lease_id",
            }
        ),
    )
    nonce = string_value(request["nonce"], "WorkerLeaseRequest.nonce", max_length=64)
    if (
        len(nonce) != 64
        or any(character not in "0123456789abcdef" for character in nonce)
        or request["operation"] not in ("observe", "release")
        or request["provision_request_identity"] != record["request_identity"]
        or request["request_id"] != record["request"]["request_id"]
        or request["worker_id"] != record["request"]["worker_id"]
    ):
        refuse("lease_invalid", "Lease request differs from its allocation journal.")
    if request["lease_id"] is not None:
        string_value(
            request["lease_id"], "WorkerLeaseRequest.lease_id", max_length=1024
        )
        if (
            record["response"] is None
            or request["lease_id"] != record["response"]["lease_id"]
        ):
            refuse(
                "lease_mismatch", "Lease identity differs from the saved allocation."
            )
    return request


def _response(value, request, record):
    response = contract_fields(
        value,
        path="WorkerLeaseResponse",
        schema_uri=RESPONSE_SCHEMA,
        required=frozenset(
            {"request_identity", "status", "provision_response", "expires_at"}
        ),
    )
    if response["request_identity"] != canonical_identity(request).uri:
        refuse("lease_mismatch", "Lease reply does not match this management request.")
    if response["status"] not in ("ready", "pending", "absent", "released"):
        refuse("lease_invalid", "Unknown provider lease status.")
    if request["operation"] == "release" and response["status"] not in (
        "pending",
        "released",
    ):
        refuse(
            "lease_invalid", "Release requires an explicit pending or released reply."
        )
    if response["status"] == "ready":
        validate_response(response["provision_response"], record["request"])
        _expiry(response["expires_at"])
        if (
            record["response"] is not None
            and record["response"] != response["provision_response"]
        ):
            refuse("lease_mismatch", "Provider returned a different allocation.")
    elif (
        response["provision_response"] is not None or response["expires_at"] is not None
    ):
        refuse("lease_invalid", "A non-ready reply cannot assert an available worker.")
    return response


def validate_saved_management(record):
    if record.get("managed") is not True:
        refuse("lease_invalid", "Lease management requires a bound allocation record.")
    management = contract_fields(
        record["management"],
        path="WorkerLeaseManagement",
        schema_uri=JOURNAL_SCHEMA,
        required=frozenset({"state", "request", "response", "release_request"}),
    )
    request = _request(management["request"], record)
    release = management["release_request"]
    if release is not None and _request(release, record)["operation"] != "release":
        refuse("lease_invalid", "Saved release intent must be a release request.")
    if request["operation"] == "release" and request != release:
        refuse("lease_invalid", "Release retry must preserve its original request.")
    if management["state"] == "pending":
        if management["response"] is not None or record["status"] == "released":
            refuse("lease_invalid", "Pending management cannot assert completion.")
    elif management["state"] == "complete":
        response = _response(management["response"], request, record)
        if (record["status"] == "released") != (response["status"] == "released"):
            refuse("lease_invalid", "Release journal and provider reply disagree.")
    else:
        refuse("lease_invalid", "Unknown lease management state.")
    if release is not None and record["status"] not in ("releasing", "released"):
        refuse("lease_invalid", "Release intent cannot return to ready or registered.")


def require_recoverable_lease(record):
    management = record["management"]
    response = management["response"]
    if (
        record["status"] in ("releasing", "released")
        or management["state"] != "complete"
        or response["status"] != "ready"
        or _expiry(response["expires_at"]) <= datetime.now(UTC)
    ):
        refuse(
            "lease_unavailable",
            "Recovery requires an observed, unexpired lease with no release intent.",
        )


def _unregister_owned(record) -> bool:
    def transform(catalog):
        existing = next(
            (
                w
                for w in catalog.workers
                if w.worker_id == record["request"]["worker_id"]
            ),
            None,
        )
        if existing is None:
            return catalog
        if record["response"] is None or existing != registered_worker(record):
            refuse(
                "registration_conflict",
                "Worker registration changed; preserve it and inspect ownership.",
            )
        return ExecutionWorkerCatalog(
            tuple(w for w in catalog.workers if w != existing)
        )

    return bool(change_registry(Path(record["catalog_path"]), transform)[1])


def _configuration(config_path, environment, record):
    if record.get("managed") is not True:
        refuse(
            "management_unconfigured",
            "This allocation predates managed registration; reconcile its ownership.",
        )
    config, child, _ = admitted(config_path, environment, allow_disabled=True)
    if not config.management_command:
        refuse(
            "management_unconfigured", "Configure a separate lease management command."
        )
    # Disabling allocation must leave explicit cleanup available. Other command,
    # environment, deadline or provider changes require ownership reconciliation.
    identity = canonical_identity(replace(config, enabled=True).to_dict()).uri
    if identity != record["config_identity"]:
        refuse(
            "config_changed", "Lease management must use the allocation configuration."
        )
    return config, child


@contextmanager
def _lease_lock(lock_path: Path, deadline_monotonic: float | None = None):
    if deadline_monotonic is None:
        with exclusive_cache_lock(lock_path):
            yield
        return
    remaining = deadline_monotonic - time.monotonic()
    if remaining <= 0:
        refuse(
            "deadline_exceeded",
            "Lease operation deadline expired before acquiring its journal lock.",
        )
    try:
        with exclusive_cache_lock(lock_path, timeout_seconds=min(30.0, remaining)):
            yield
    except CacheLockError:
        refuse(
            "deadline_exceeded",
            "Lease operation could not acquire its journal lock before deadline.",
        )


def _remaining_seconds(deadline_monotonic: float | None) -> float | None:
    if deadline_monotonic is None:
        return None
    remaining = deadline_monotonic - time.monotonic()
    if remaining <= 0:
        refuse(
            "deadline_exceeded",
            "Lease management deadline expired before provider completion.",
        )
    return remaining


def _manage_lease_locked(
    config_path,
    path: Path,
    environment,
    *,
    operation,
    expired_only=False,
    cancel_attempt=None,
    deadline_monotonic=None,
    expected_attempt=None,
    now: datetime | None = None,
) -> tuple[dict, bool]:
    record = read_record(path)
    if expected_attempt is not None:
        dispatch = record.get("dispatch")
        if dispatch is None or dispatch["attempt"] != expected_attempt:
            refuse(
                "dispatch_changed",
                "Admitted dispatch attempt changed before terminal release.",
            )
    if record["status"] == "released":
        from .worker_lease_dispatch import release_dispatch

        release_dispatch(record, cancel_attempt)
        return record, _unregister_owned(record)
    config, child = _configuration(config_path, environment, record)
    previous = record.get("management")
    release = previous["release_request"] if previous else None
    current_utc = datetime.now(UTC) if now is None else now
    if expired_only and release is None:
        response = previous["response"] if previous else None
        if (
            previous is None
            or previous["state"] != "complete"
            or response["status"] != "ready"
            or _expiry(response["expires_at"]) > current_utc
        ):
            refuse(
                "lease_not_expired",
                "No observed expired lease is available for cleanup.",
            )
    request = (
        release
        if operation == "release" and release is not None
        else {
            "schema": REQUEST_SCHEMA,
            "operation": operation,
            "nonce": secrets.token_hex(32),
            "provision_request_identity": record["request_identity"],
            "request_id": record["request"]["request_id"],
            "worker_id": record["request"]["worker_id"],
            "lease_id": record["response"]["lease_id"] if record["response"] else None,
        }
    )
    unregistered = False
    if operation == "release":
        from .worker_lease_dispatch import release_dispatch

        draining = release_dispatch(record, cancel_attempt)
        release = request
        record["status"] = "releasing"
    record["management"] = {
        "schema": JOURNAL_SCHEMA,
        "state": "pending",
        "request": request,
        "response": None,
        "release_request": release,
    }
    write_private(path, record, limit=MAX_RECORD_BYTES)
    if operation == "release":
        # Stop future selections before asking the provider to terminate it.
        # A crash here retains the exact release request for an idempotent retry.
        unregistered = _unregister_owned(record) or unregistered
        if draining:
            refuse(
                "dispatch_draining",
                "Release intent is saved and new jobs are blocked; retry after "
                "the active attempt finishes, or cancel its exact attempt ID.",
            )
    output = invoke(
        replace(config, command=config.management_command),
        child,
        request=request,
        timeout_seconds=_remaining_seconds(deadline_monotonic),
    )
    response = _response(json.loads(output), request, record)
    current = WorkerProvisioner.from_dict(read_private(config_path))
    if replace(current, enabled=True) != replace(config, enabled=True):
        refuse("config_changed", "Lease configuration changed during management.")
    if response["status"] == "ready":
        record["response"] = response["provision_response"]
        if release is None and record["status"] != "registered":
            record["status"] = "ready"
    elif response["status"] == "released":
        record["status"] = "released"
        if "dispatch" in record:
            record["dispatch"]["state"] = "released"
    elif release is None:
        record["status"] = "uncertain"
    record["management"].update(state="complete", response=response)
    write_private(path, record, limit=MAX_RECORD_BYTES)
    check_utc = datetime.now(UTC) if now is None else max(now, datetime.now(UTC))
    if (
        release is not None
        or response["status"] in ("pending", "absent", "released")
        or (
            response["status"] == "ready"
            and _expiry(response["expires_at"]) <= check_utc
        )
    ):
        unregistered = _unregister_owned(record) or unregistered
    return record, unregistered


def manage_lease(
    config_path,
    state,
    worker_id,
    environment,
    *,
    operation,
    expired_only=False,
    cancel_attempt=None,
    deadline_monotonic=None,
    expected_attempt=None,
):
    if operation not in ("observe", "release") or (
        expired_only and operation != "release"
    ):
        raise ValueError("invalid lease management operation")
    if cancel_attempt is not None and operation != "release":
        raise ValueError("attempt cancellation requires release")
    path = operation_path(state, worker_id)
    with _lease_lock(path.with_suffix(".lock"), deadline_monotonic):
        record, _ = _manage_lease_locked(
            config_path,
            path,
            environment,
            operation=operation,
            expired_only=expired_only,
            cancel_attempt=cancel_attempt,
            deadline_monotonic=deadline_monotonic,
            expected_attempt=expected_attempt,
        )
        return record


def _has_unverified_custody(record: dict) -> bool:
    """Return True when a dispatch still holds unverified custody."""
    dispatch = record.get("dispatch")
    if dispatch is None:
        return False
    if dispatch["state"] == "uncertain" and not dispatch["cancellation_requested"]:
        return True
    outcome = dispatch.get("terminal_outcome")
    if outcome is not None and (
        outcome["evidence_manifest_identity"] is not None
        or outcome["evidence_reference_identity"] is not None
    ):
        if (
            outcome["custody_receipt_identity"] is None
            or dispatch.get("custody_receipt_identity") is None
        ):
            return True
    return False


def _validate_lease_record_path(
    resolved_state: Path,
    path: Path,
    *,
    allow_missing: bool = False,
) -> bool:
    """Verify non-symlink, regular-file, size, and containment bounds."""
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        if allow_missing:
            return False
        refuse("invalid_file", "Expected a bounded regular private JSON file.")
    except OSError:
        refuse("invalid_file", "Expected a bounded regular private JSON file.")
    if stat_is_link_or_reparse(metadata) or not stat.S_ISREG(metadata.st_mode):
        refuse(
            "invalid_file",
            "Managed lease record must be a regular non-symlink file.",
        )
    if metadata.st_size > MAX_RECORD_BYTES:
        refuse("too_large", "Managed lease record exceeds its size limit.")
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        refuse("invalid_file", "Managed lease record cannot be resolved safely.")
    if resolved.parent != resolved_state:
        refuse(
            "invalid_file",
            "Managed lease record escapes its state directory.",
        )
    return True


def _scan_lease_records(
    state: Path,
    *,
    worker_ids: Iterable[str] | None = None,
    max_files: int = MAX_RECONCILE_FILES,
) -> tuple[Path | None, tuple[tuple[str, Path], ...]]:
    if type(max_files) is not int or not 1 <= max_files <= MAX_RECONCILE_FILES:
        raise ValueError(f"max_files must be an integer in 1..{MAX_RECONCILE_FILES}")
    state_path = Path(state)
    try:
        require_safe_directory(state_path.absolute(), allow_missing=True)
    except UnsafeFilesystemPathError:
        refuse("invalid_file", "Managed lease state directory is unsafe.")
    if worker_ids is not None:
        selected_ids = sorted({_identifier(item, "worker_id") for item in worker_ids})
        if len(selected_ids) > max_files:
            refuse(
                "too_many_leases",
                "Requested worker selection exceeds the reconciliation file bound.",
            )
        if not state_path.exists():
            refuse(
                "invalid_file",
                "Managed lease record does not exist for the requested worker.",
            )
        resolved_state = state_path.resolve(strict=True)
        selected: list[tuple[str, Path]] = []
        for worker_id in selected_ids:
            candidate = operation_path(resolved_state, worker_id)
            _validate_lease_record_path(resolved_state, candidate)
            selected.append((worker_id, candidate))
        return resolved_state, tuple(selected)
    if not state_path.exists():
        return None, ()
    resolved_state = state_path.resolve(strict=True)
    records: list[tuple[str, Path]] = []
    entry_count = 0
    try:
        with os.scandir(resolved_state) as scanner:
            for entry in scanner:
                entry_count += 1
                if entry_count > MAX_RECONCILE_ENTRIES:
                    refuse(
                        "too_many_leases",
                        "Managed lease state directory exceeds its entry bound.",
                    )
                try:
                    metadata = entry.stat(follow_symlinks=False)
                except OSError:
                    refuse(
                        "invalid_file",
                        "Managed lease state entry could not be inspected safely.",
                    )
                if stat_is_link_or_reparse(metadata):
                    refuse(
                        "invalid_file",
                        "Managed lease state directory must not contain symlinks.",
                    )
                if stat.S_ISDIR(metadata.st_mode):
                    refuse(
                        "invalid_file",
                        "Managed lease state directory must not contain "
                        "subdirectories.",
                    )
                if not stat.S_ISREG(metadata.st_mode):
                    refuse(
                        "invalid_file",
                        "Managed lease state directory must contain only regular "
                        "files.",
                    )
                name = entry.name
                if name.endswith(".lock") or name.startswith(".provision-"):
                    continue
                if not name.endswith(".json"):
                    refuse(
                        "invalid_file",
                        "Unexpected file in managed lease state directory.",
                    )
                stem = name[:-5]
                try:
                    _identifier(stem, "worker_id")
                except ContractValidationError:
                    refuse(
                        "invalid_file",
                        "Managed lease filename is not a valid worker identifier.",
                    )
                if metadata.st_size > MAX_RECORD_BYTES:
                    refuse(
                        "too_large",
                        "Managed lease record exceeds its size limit.",
                    )
                candidate = resolved_state / name
                _validate_lease_record_path(resolved_state, candidate)
                records.append((stem, candidate))
                if len(records) > max_files:
                    refuse(
                        "too_many_leases",
                        "Managed lease state directory exceeds the reconciliation "
                        "file bound.",
                    )
    except ExecutionDispatchAdapterError:
        raise
    except OSError:
        refuse("invalid_file", "Managed lease state directory could not be scanned.")
    records.sort(key=lambda item: item[0])
    return resolved_state, tuple(records)


def _entry(
    worker_id: str,
    *,
    action: str,
    reason: str,
    status_before: str | None = None,
    status_after: str | None = None,
    reap_eligible: bool = False,
    unregistered: bool = False,
    provider_invoked: bool = False,
    expires_at: str | None = None,
    attempt: str | None = None,
    error_code: str | None = None,
) -> dict[str, object]:
    return {
        "worker_id": worker_id,
        "action": action,
        "reason": reason,
        "status_before": status_before,
        "status_after": status_after,
        "reap_eligible": reap_eligible,
        "unregistered": unregistered,
        "provider_invoked": provider_invoked,
        "expires_at": expires_at,
        "attempt": attempt,
        "error_code": error_code,
    }


def _reconcile_one_locked(
    config_path: Path,
    path: Path,
    worker_id: str,
    environment,
    *,
    reap: bool,
    deadline_monotonic: float | None,
    now_utc,
) -> dict[str, object]:
    record = read_record(path)
    status_before = record["status"]
    dispatch = record.get("dispatch")
    attempt = None if dispatch is None else dispatch["attempt"]
    if record.get("managed") is not True:
        return _entry(
            worker_id,
            action="skipped",
            reason="unmanaged",
            status_before=status_before,
            status_after=status_before,
            attempt=attempt,
        )
    if status_before == "released":
        try:
            unregistered = _unregister_owned(record)
        except ExecutionDispatchAdapterError as exc:
            if exc.code == "worker.provisioner_registration_conflict":
                return _entry(
                    worker_id,
                    action="conflict",
                    reason="registration_conflict",
                    status_before=status_before,
                    status_after=status_before,
                    attempt=attempt,
                    error_code=exc.code,
                )
            raise
        return _entry(
            worker_id,
            action="already_released",
            reason="already_released",
            status_before=status_before,
            status_after="released",
            unregistered=unregistered,
            attempt=attempt,
        )
    cancellation_requested = (
        False if dispatch is None else bool(dispatch["cancellation_requested"])
    )
    active_dispatch = (
        dispatch is not None
        and dispatch["state"] == "active"
        and not cancellation_requested
    )
    uncertain_custody = _has_unverified_custody(record)

    if status_before == "releasing":
        try:
            unregistered = _unregister_owned(record)
        except ExecutionDispatchAdapterError as exc:
            if exc.code == "worker.provisioner_registration_conflict":
                return _entry(
                    worker_id,
                    action="conflict",
                    reason="registration_conflict",
                    status_before=status_before,
                    status_after=status_before,
                    attempt=attempt,
                    error_code=exc.code,
                )
            raise
        if active_dispatch or uncertain_custody:
            return _entry(
                worker_id,
                action="retained",
                reason=(
                    "active_dispatch_draining"
                    if active_dispatch
                    else "uncertain_dispatch_custody"
                ),
                status_before=status_before,
                status_after=status_before,
                unregistered=unregistered,
                attempt=attempt,
            )
        if not reap:
            return _entry(
                worker_id,
                action="releasing",
                reason="release_pending",
                status_before=status_before,
                status_after=status_before,
                reap_eligible=True,
                unregistered=unregistered,
                attempt=attempt,
            )
        updated, rel_unreg = _manage_lease_locked(
            config_path,
            path,
            environment,
            operation="release",
            deadline_monotonic=deadline_monotonic,
            now=now_utc(),
        )
        if updated["status"] == "released":
            return _entry(
                worker_id,
                action="reaped",
                reason="release_completed",
                status_before=status_before,
                status_after="released",
                unregistered=unregistered or rel_unreg,
                provider_invoked=True,
                attempt=attempt,
            )
        return _entry(
            worker_id,
            action="releasing",
            reason="release_pending",
            status_before=status_before,
            status_after=updated["status"],
            reap_eligible=True,
            unregistered=unregistered or rel_unreg,
            provider_invoked=True,
            attempt=attempt,
        )

    if active_dispatch and _expiry(dispatch["deadline_at"]) > now_utc():
        return _entry(
            worker_id,
            action="protected",
            reason="active_dispatch",
            status_before=status_before,
            status_after=status_before,
            expires_at=dispatch["deadline_at"],
            attempt=attempt,
        )

    observed, obs_unreg = _manage_lease_locked(
        config_path,
        path,
        environment,
        operation="observe",
        deadline_monotonic=deadline_monotonic,
        now=now_utc(),
    )
    response = observed["management"]["response"]
    provider_status = response["status"]
    expires_at = response["expires_at"]
    if provider_status == "released":
        return _entry(
            worker_id,
            action="already_released",
            reason="provider_released",
            status_before=status_before,
            status_after=observed["status"],
            unregistered=obs_unreg,
            provider_invoked=True,
            attempt=attempt,
        )
    if active_dispatch or uncertain_custody:
        if (
            active_dispatch
            and provider_status == "ready"
            and _expiry(expires_at) > now_utc()
        ):
            return _entry(
                worker_id,
                action="protected",
                reason="active_dispatch",
                status_before=status_before,
                status_after=observed["status"],
                unregistered=obs_unreg,
                provider_invoked=True,
                expires_at=expires_at,
                attempt=attempt,
            )
        return _entry(
            worker_id,
            action="retained",
            reason=(
                "active_dispatch_draining"
                if active_dispatch
                else "uncertain_dispatch_custody"
            ),
            status_before=status_before,
            status_after=observed["status"],
            unregistered=obs_unreg,
            provider_invoked=True,
            expires_at=expires_at,
            attempt=attempt,
        )
    if provider_status == "ready" and _expiry(expires_at) > now_utc():
        reason = (
            "recovered_ready"
            if status_before == "uncertain" and observed["status"] == "ready"
            else "lease_valid"
        )
        return _entry(
            worker_id,
            action="active",
            reason=reason,
            status_before=status_before,
            status_after=observed["status"],
            unregistered=obs_unreg,
            provider_invoked=True,
            expires_at=expires_at,
            attempt=attempt,
        )
    if provider_status == "ready":
        if not reap:
            return _entry(
                worker_id,
                action="expired",
                reason="lease_expired",
                status_before=status_before,
                status_after=observed["status"],
                reap_eligible=True,
                unregistered=obs_unreg,
                provider_invoked=True,
                expires_at=expires_at,
                attempt=attempt,
            )
        updated, rel_unreg = _manage_lease_locked(
            config_path,
            path,
            environment,
            operation="release",
            expired_only=True,
            deadline_monotonic=deadline_monotonic,
            now=now_utc(),
        )
        if updated["status"] == "released":
            return _entry(
                worker_id,
                action="reaped",
                reason="lease_expired",
                status_before=status_before,
                status_after="released",
                unregistered=obs_unreg or rel_unreg,
                provider_invoked=True,
                expires_at=expires_at,
                attempt=attempt,
            )
        return _entry(
            worker_id,
            action="releasing",
            reason="release_pending",
            status_before=status_before,
            status_after=updated["status"],
            reap_eligible=True,
            unregistered=obs_unreg or rel_unreg,
            provider_invoked=True,
            expires_at=expires_at,
            attempt=attempt,
        )

    # provider_status in ("absent", "pending") with no active/uncertain dispatch
    orphan_reason = f"provider_{provider_status}"
    if not reap:
        return _entry(
            worker_id,
            action="orphaned",
            reason=orphan_reason,
            status_before=status_before,
            status_after=observed["status"],
            reap_eligible=True,
            unregistered=obs_unreg,
            provider_invoked=True,
            attempt=attempt,
        )
    updated, rel_unreg = _manage_lease_locked(
        config_path,
        path,
        environment,
        operation="release",
        deadline_monotonic=deadline_monotonic,
        now=now_utc(),
    )
    if updated["status"] == "released":
        return _entry(
            worker_id,
            action="reaped",
            reason=orphan_reason,
            status_before=status_before,
            status_after="released",
            unregistered=obs_unreg or rel_unreg,
            provider_invoked=True,
            attempt=attempt,
        )
    return _entry(
        worker_id,
        action="releasing",
        reason="release_pending",
        status_before=status_before,
        status_after=updated["status"],
        reap_eligible=True,
        unregistered=obs_unreg or rel_unreg,
        provider_invoked=True,
        attempt=attempt,
    )


def reconcile_leases(
    config_path,
    state,
    environment,
    *,
    reap: bool = False,
    worker_ids: Iterable[str] | None = None,
    max_files: int = MAX_RECONCILE_FILES,
    deadline_monotonic: float | None = None,
    lock_timeout_seconds: float | None = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> dict[str, object]:
    """Scan, enforce expiry on, and optionally reap managed leases within bounds.

    Never allocates, never touches static registrations, and never releases
    cleanup authority while an active job is draining or custody is unverified.
    """
    if type(reap) is not bool:
        raise ValueError("reap must be a boolean")
    if lock_timeout_seconds is not None and (
        isinstance(lock_timeout_seconds, bool)
        or not isinstance(lock_timeout_seconds, (int, float))
        or not 0 < lock_timeout_seconds <= 30.0
    ):
        raise ValueError("lock_timeout_seconds must be in (0, 30]")
    started = time.monotonic()
    observed_at = datetime.now(UTC)

    def _now_utc() -> datetime:
        return max(
            datetime.now(UTC),
            observed_at + timedelta(seconds=time.monotonic() - started),
        )

    resolved_state, candidates = _scan_lease_records(
        Path(state),
        worker_ids=worker_ids,
        max_files=max_files,
    )
    entries: list[dict[str, object]] = []
    truncated = False
    config_target = Path(config_path)
    for worker_id, path in candidates:
        if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
            truncated = True
            break
        lock_deadline = deadline_monotonic
        if lock_timeout_seconds is not None:
            per_lease_deadline = time.monotonic() + float(lock_timeout_seconds)
            lock_deadline = (
                per_lease_deadline
                if lock_deadline is None
                else min(lock_deadline, per_lease_deadline)
            )
        try:
            with _lease_lock(path.with_suffix(".lock"), lock_deadline):
                assert resolved_state is not None
                if not _validate_lease_record_path(
                    resolved_state, path, allow_missing=True
                ):
                    entries.append(
                        _entry(
                            worker_id,
                            action="skipped",
                            reason="record_removed",
                        )
                    )
                    continue
                try:
                    item = _reconcile_one_locked(
                        config_target,
                        path,
                        worker_id,
                        environment,
                        reap=reap,
                        deadline_monotonic=deadline_monotonic,
                        now_utc=_now_utc,
                    )
                except ExecutionDispatchAdapterError as exc:
                    if exc.code in _STRUCTURAL_ERROR_CODES:
                        raise
                    status_after: str | None = None
                    try:
                        status_after = read_record(path)["status"]
                    except Exception:
                        status_after = None
                    if exc.code == "worker.provisioner_registration_conflict":
                        item = _entry(
                            worker_id,
                            action="conflict",
                            reason="registration_conflict",
                            status_after=status_after,
                            error_code=exc.code,
                        )
                    elif (
                        exc.code == "worker.provisioner_deadline_exceeded"
                        and deadline_monotonic is not None
                        and time.monotonic() >= deadline_monotonic
                    ):
                        entries.append(
                            _entry(
                                worker_id,
                                action="error",
                                reason="deadline_exceeded",
                                status_after=status_after,
                                error_code=exc.code,
                            )
                        )
                        truncated = True
                        break
                    else:
                        item = _entry(
                            worker_id,
                            action="error",
                            reason="provider_error",
                            status_after=status_after,
                            error_code=exc.code,
                        )
                entries.append(item)
        except ExecutionDispatchAdapterError as exc:
            if exc.code == "worker.provisioner_deadline_exceeded":
                if (
                    deadline_monotonic is not None
                    and time.monotonic() >= deadline_monotonic
                ):
                    truncated = True
                    break
                entries.append(
                    _entry(
                        worker_id,
                        action="contended",
                        reason="lock_contended",
                        error_code=exc.code,
                    )
                )
                continue
            raise

    counts = {action: 0 for action in _RECONCILIATION_ACTIONS}
    for item in entries:
        counts[str(item["action"])] += 1
    ok = not truncated and not any(
        counts[key] for key in ("error", "conflict", "contended")
    )
    return {
        "schema": RECONCILIATION_SCHEMA,
        "state_path": str(Path(state)),
        "reap": reap,
        "ok": ok,
        "truncated": truncated,
        "scanned": len(entries),
        "counts": counts,
        "entries": entries,
    }
