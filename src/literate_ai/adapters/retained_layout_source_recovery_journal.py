"""Bounded immutable source-recovery direction intent before original effects.

Historical journal data cannot restore a live recovery owner or grant admission.
Publication requires the acknowledged current mixed-location recovery leases.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.contracts.identity import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)

from .exclusive_file import publish_file_between_owned_parents_exclusive
from .retained_layout_recovery import (
    _RECORD_BYTES,
    _file_stamp,
    _fill_file,
    _private_directory,
    _read_file,
    read_layout_recovery_intent,
)
from .retained_layout_source_observation import (
    SourcePlacementObservation,
    observe_source_placement,
    validate_saved_source_observation,
)
from .retained_layout_source_recovery_custody import InitialSourceRecoveryCustody
from .retained_layout_source_recovery_plan import _recovery_document
from .retained_layout_source_reservation import read_source_placement_reservation
from .retained_project_inputs import _directory_access, _root

_SCHEMA = "literate-ai/initial-source-recovery-journal@1"


@dataclass(frozen=True, slots=True)
class StoredSourceRecoveryJournal:
    path: Path
    identity: str
    canonical_bytes: bytes
    physical: tuple[int, ...]

    def to_dict(self):
        return json.loads(self.canonical_bytes)


def _journal_path(reservation):
    # One immutable initial direction per reservation. A different reviewed plan
    # must not create a second origin outside the future causal-history protocol.
    digest = canonical_identity(
        {
            "schema": _SCHEMA,
            "reservation_identity": reservation.identity,
        }
    ).digest
    return reservation.path.parent / ("recover-source-" + digest + ".json")


def _validate(document, root, reservation, store_node, record_node):
    if (
        not isinstance(document, dict)
        or set(document)
        != {
            "schema",
            "project_root",
            "reservation_path",
            "reservation_identity",
            "reviewed_plan_identity",
            "reviewed_plan",
            "initial_observation_identity",
            "initial_observation",
            "store_node",
            "record_node",
            "mutation_authorized",
        }
        or document["schema"] != _SCHEMA
        or document["project_root"] != str(root)
        or document["reservation_path"] != str(reservation.path)
        or document["reservation_identity"] != reservation.identity
        or document["store_node"] != list(store_node)
        or document["record_node"] != list(record_node)
        or document["mutation_authorized"] is not False
    ):
        raise ValueError("Source recovery journal scope or physical binding differs")
    source = reservation.plan.to_dict()
    intent = read_layout_recovery_intent(
        Path(source["intent_path"]),
        project_root=root,
        expected_identity=source["intent_identity"],
    )
    saved = document["initial_observation"]
    observation = SourcePlacementObservation(
        document["initial_observation_identity"], canonical_json_bytes(saved)
    )
    validate_saved_source_observation(reservation, intent.to_dict(), observation)
    plan = document["reviewed_plan"]
    if (
        not isinstance(plan, dict)
        or plan.get("direction") not in ("finish", "rollback")
        or canonical_identity(plan).uri != document["reviewed_plan_identity"]
        or _recovery_document(root, reservation, observation, plan["direction"]) != plan
    ):
        raise ValueError("Source recovery journal reviewed plan differs")


def _read_initial_source_recovery_journal(
    path: Path,
    *,
    project_root: Path,
    reservation_path: Path,
    expected_reservation_identity: str,
    expected_identity: str,
    _maximum_bytes: int | None = None,
) -> StoredSourceRecoveryJournal:
    """Reopen exact immutable historical data without observing current source."""
    if os.name == "nt":
        raise ValueError("Source recovery journals require POSIX")
    maximum_bytes = (
        _RECORD_BYTES if _maximum_bytes is None else min(_RECORD_BYTES, _maximum_bytes)
    )
    if maximum_bytes < 1:
        raise ValueError("Source recovery journal byte budget is exhausted")
    ContentIdentity.parse_uri(expected_identity)
    root, path = _root(Path(project_root)), Path(path)
    reservation = read_source_placement_reservation(
        root, reservation_path, expected_identity=expected_reservation_identity
    )
    if path.parent != reservation.path.parent:
        raise ValueError("Source recovery journal is outside its private store")
    store_node = _private_directory(path.parent)
    with _directory_access(path.parent) as access:
        parent = access.directory(())[0]
        raw, physical = _read_file(parent, path.name, maximum_bytes)
        document = json.loads(raw)
        if (
            physical[7] != os.getuid()
            or stat.S_IMODE(physical[2]) != 0o600
            or canonical_json_bytes(document) != raw
            or canonical_identity(document).uri != expected_identity
        ):
            raise ValueError("Source recovery journal bytes or ownership differ")
        _validate(document, root, reservation, store_node, physical[:3])
        if path != _journal_path(reservation):
            raise ValueError("Source recovery journal is not at its canonical path")
        again, closing = _read_file(parent, path.name, maximum_bytes)
        if again != raw or closing != physical:
            raise ValueError("Source recovery journal changed during reading")
        if (
            read_source_placement_reservation(
                root, reservation.path, expected_identity=reservation.identity
            )
            != reservation
        ):
            raise ValueError(
                "Source recovery reservation changed during journal reading"
            )
        access.require_current()
    return StoredSourceRecoveryJournal(path, expected_identity, raw, physical)


def read_source_recovery_journal(
    path: Path,
    *,
    project_root: Path,
    reservation_path: Path,
    expected_reservation_identity: str,
    expected_identity: str,
) -> StoredSourceRecoveryJournal:
    """Read initial or renewed history without assuming it is the live tip."""
    read_source_recovery_direction_journal = load_symbol(
        "literate_ai.adapters.retained_layout_source_recovery_history",
        "read_source_recovery_direction_journal",
    )

    root = _root(Path(project_root))
    reservation = read_source_placement_reservation(
        root, reservation_path, expected_identity=expected_reservation_identity
    )
    reader = (
        _read_initial_source_recovery_journal
        if Path(path) == _journal_path(reservation)
        else read_source_recovery_direction_journal
    )
    return reader(
        Path(path),
        project_root=root,
        reservation_path=reservation.path,
        expected_reservation_identity=reservation.identity,
        expected_identity=expected_identity,
    )


def prepare_source_recovery_journal(
    custody: InitialSourceRecoveryCustody, *, expected_plan_identity: str
) -> StoredSourceRecoveryJournal:
    """Persist one exact direction and initial observation, leaving source intact."""
    if type(custody) is not InitialSourceRecoveryCustody:
        raise TypeError("Source recovery journal requires live recovery custody")
    custody.revalidate()
    if custody.plan.identity != expected_plan_identity:
        raise ValueError("Source recovery journal acknowledgement differs")
    reservation = custody.reservation
    observation = observe_source_placement(custody.root, reservation)
    if observation.identity != custody.plan.to_dict()["observation_identity"]:
        raise ValueError("Source recovery observation changed before journal")
    path = _journal_path(reservation)
    store_node = _private_directory(path.parent)
    document = {
        "schema": _SCHEMA,
        "project_root": str(custody.root),
        "reservation_path": str(reservation.path),
        "reservation_identity": reservation.identity,
        "reviewed_plan_identity": custody.plan.identity,
        "reviewed_plan": custody.plan.to_dict(),
        "initial_observation_identity": observation.identity,
        "initial_observation": observation.to_dict(),
        "store_node": store_node,
        "record_node": (0, 0, stat.S_IFREG | 0o600),
        "mutation_authorized": False,
    }
    if len(canonical_json_bytes(document)) > _RECORD_BYTES - 256:
        raise ValueError("Source recovery journal exceeds its record bound")
    with _directory_access(path.parent) as access:
        parent = access.directory(())[0]
        if os.path.lexists(path):
            raise FileExistsError(
                "Source recovery journal exists; explicit resume required"
            )
        custody.revalidate()
        name = ".source-recovery-stage-" + secrets.token_hex(12)
        descriptor = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=parent,
        )
        try:
            os.fchmod(descriptor, 0o600)
            document["record_node"] = _file_stamp(os.fstat(descriptor))[:3]
            raw = canonical_json_bytes(document)
            if len(raw) > _RECORD_BYTES:
                raise ValueError("Source recovery journal exceeds its record bound")
            physical = _fill_file(descriptor, parent, name, raw, 0o600)
        finally:
            os.close(descriptor)
        os.fsync(parent)
        custody.revalidate()
        access.require_current()
        publish_file_between_owned_parents_exclusive(
            path.parent / name,
            path,
            expected_source=physical,
            expected_source_parent=store_node,
            expected_destination_parent=store_node,
            expected_identity="sha256:" + hashlib.sha256(raw).hexdigest(),
            maximum_bytes=_RECORD_BYTES,
        )
        custody.revalidate()
        stored = read_source_recovery_journal(
            path,
            project_root=custody.root,
            reservation_path=reservation.path,
            expected_reservation_identity=reservation.identity,
            expected_identity=canonical_identity(document).uri,
        )
        custody.revalidate()
        return stored
