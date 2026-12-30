"""Fresh strict evidence publication with durable, exclusively moved metadata."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path

from literate_ai._cache_lock import CacheLockError, _acquire, _release
from literate_ai.contracts import (
    ContentIdentity,
    ProjectInitializationBaseline,
    canonical_json_bytes,
)
from literate_ai.contracts.retained_project import RetainedProjectLimits

from .exclusive_file import (
    file_observation_stamp,
    publish_file_between_owned_parents_exclusive,
)
from .harness_inventory import (
    HARNESS_BASELINE_SCHEMA,
    HARNESS_PARITY_SCHEMA,
    legacy_shim_authority,
)
from .lifecycle_lock import _LifecycleRuntimeCustody
from .project_initialization import INITIALIZATION_BASELINE_FILE
from .retained_layout_recovery import (
    _PAYLOAD_LIMITS,
    _RECORD_BYTES,
    _fill_file,
    _names,
    _private_directory,
    _read_file,
    _write_file,
)
from .retained_project_inputs import _directory_access, _root
from .selected_evidence_directions import (
    LEGACY_PUBLICATION_SCHEMA,
    reserved_direction_policy,
)
from .selected_evidence_records import (
    LIFT_PATH,
    PUBLICATION_SCHEMA,
    SavedEvidencePublication,
    _directory_identity,
    observe_evidence_publication,
    project_state,
)
from .selected_harness_evidence import capture_selected_harness_evidence
from .selected_harness_source import (
    SelectedHarnessSource,
    capture_selected_harness_source,
)


class EvidencePublicationError(ValueError):
    def __init__(self, phase, store, record_identity=None):
        super().__init__(
            f"Evidence publication stopped during {phase}; retained store: {store}"
        )
        self.phase, self.store, self.record_identity = (
            phase,
            Path(store),
            record_identity,
        )


def _bytes(root, relative):
    parts = relative.split("/")
    with _directory_access(root) as access:
        return _read_file(
            access.directory(tuple(parts[:-1]))[0],
            parts[-1],
            _PAYLOAD_LIMITS.max_file_bytes,
        )[0]


def _payloads(source, evidence):
    result = evidence.to_dict()
    baseline, parity = result["direct_run"], result["wrapper_parity"]
    if (
        baseline.get("schema") != HARNESS_BASELINE_SCHEMA
        or baseline.get("state") != "passed"
        or parity.get("schema") != HARNESS_PARITY_SCHEMA
        or parity.get("state") != "passed"
    ):
        raise ValueError(
            "Fresh selected baseline/parity did not pass their actual producers"
        )
    root = source.project_root
    from literate_ai.projects import ProjectConfigurationStore

    fw_ctx = ProjectConfigurationStore.context(root)

    def _fw_rel(rel: str) -> str:
        return fw_ctx.framework_path(rel).relative_to(root).as_posix()

    inventory_rel = _fw_rel(".literate/harness-inventory.json")
    lift_rel = _fw_rel(LIFT_PATH)
    baseline_rel = _fw_rel(".literate/legacy-harness-baseline.json")
    parity_rel = _fw_rel(".literate/legacy-wrapper-parity.json")
    init_baseline_rel = _fw_rel(INITIALIZATION_BASELINE_FILE)

    inventory = json.loads(_bytes(root, inventory_rel))
    lift = json.loads(_bytes(root, lift_rel))
    if lift.get("state") != "placed-awaiting-evidence-renewal":
        raise ValueError(
            "Initial evidence publication requires pending placement evidence"
        )
    lift.update(state="passed", source_content_identity=source.tree.identity)
    # The actual reports remain available in their ordinary evidence files.
    from literate_ai.contracts.identity import canonical_identity

    lift["baseline_identity"] = canonical_identity(baseline).uri
    lift["phase_11_parity_identity"] = canonical_identity(parity).uri
    updates = {
        baseline_rel: canonical_json_bytes(baseline) + b"\n",
        parity_rel: canonical_json_bytes(parity) + b"\n",
        **{
            name: text.encode("utf-8")
            for name, text in legacy_shim_authority(
                inventory, baseline, wrapper_component=source.layout.wrapper_component
            ).items()
        },
        lift_rel: canonical_json_bytes(lift) + b"\n",
    }
    initial = ProjectInitializationBaseline.from_dict(
        json.loads(_bytes(root, init_baseline_rel))
    )
    if not set(updates).issubset({item.path for item in initial.files}):
        raise ValueError("Evidence renewal targets are not initialized framework files")
    initial = replace(
        initial,
        files=tuple(
            replace(
                item,
                size=len(updates[item.path]),
                identity=ContentIdentity.parse_uri(
                    "sha256:" + hashlib.sha256(updates[item.path]).hexdigest()
                ),
            )
            if item.path in updates
            else item
            for item in initial.files
        ),
    )
    updates[init_baseline_rel] = canonical_json_bytes(initial.to_dict()) + b"\n"
    changed = {
        name: content
        for name, content in updates.items()
        if _bytes(root, name) != content
    }
    if not changed or LIFT_PATH not in changed:
        raise ValueError("Initial evidence publication lacks its final commit record")
    if (
        len(changed) > _PAYLOAD_LIMITS.max_entries
        or sum(map(len, changed.values())) > _PAYLOAD_LIMITS.max_total_bytes
        or any(len(raw) > _PAYLOAD_LIMITS.max_file_bytes for raw in changed.values())
    ):
        raise ValueError("Initial evidence metadata exceeds its bounded payload")
    return [(name, changed[name]) for name in sorted(changed) if name != LIFT_PATH] + [
        (LIFT_PATH, changed[LIFT_PATH])
    ]


def _current_record(saved, descriptor, physical):
    with _directory_access(saved.path.parent) as access:
        raw, current = _read_file(
            access.directory(())[0], saved.path.name, _RECORD_BYTES
        )
        if (
            raw != saved.canonical_bytes
            or current != physical
            or file_observation_stamp(os.fstat(descriptor)) != physical
        ):
            raise ValueError("Evidence publication record lease changed")


def _sync_recovery_namespace(saved, primary_descriptor):
    """Make the existing mutex and recovery-directory bindings durable first."""
    os.fsync(primary_descriptor)
    root = Path(saved.to_dict()["project_root"])
    from .lifecycle_lock import project_lifecycle_lock_path

    primary = project_lifecycle_lock_path(root)
    for path in (
        primary.parent,
        primary.parent.parent,
        root,
        saved.path.parent,
        saved.path.parent.parent,
    ):
        with _directory_access(path) as access:
            if access is None:
                raise ValueError(
                    "Evidence publication durability requires native access"
                )
            os.fsync(access.directory(())[0])


def _move_metadata_step(saved, progress, *, forward, owner):
    """One exclusive effect. Its caller holds and revalidates actual live leases."""
    if type(owner) is not EvidencePublicationExecution or owner.saved != saved:
        raise TypeError("Live evidence publication execution required")
    owner._check()
    document = saved.to_dict()
    root, store = Path(document["project_root"]), saved.path.parent
    index, publish = divmod(progress if forward else progress - 1, 2)
    row = document["files"][index]
    if publish:
        before, after = store / "new" / str(index), root / row["path"]
        physical, digest = row["new_physical"], row["new_sha256"]
        before_parent = document["store_frames"]["new"]
        after_parent = _project_parent(document, row["path"])
    else:
        before, after = root / row["path"], store / "old" / str(index)
        physical, digest = row["old_physical"], row["old_sha256"]
        before_parent = _project_parent(document, row["path"])
        after_parent = document["store_frames"]["old"]
    if not forward:
        before, after = after, before
        before_parent, after_parent = after_parent, before_parent
    if _directory_identity(
        file_observation_stamp(before.parent.lstat())
    ) != _directory_identity(before_parent) or _directory_identity(
        file_observation_stamp(after.parent.lstat())
    ) != _directory_identity(after_parent):
        raise ValueError("Evidence publication move parent changed")
    publish_file_between_owned_parents_exclusive(
        before,
        after,
        expected_source=tuple(physical),
        expected_source_parent=tuple(before_parent[:3]),
        expected_destination_parent=tuple(after_parent[:3]),
        expected_identity="sha256:" + digest,
        maximum_bytes=physical[3] or 1,
    )


_EXECUTION_KEY = object()


def _project_parent(document, relative):
    parent = relative.rpartition("/")[0]
    return (
        document["before"]["directories"][parent]
        if parent
        else document["before"]["root"]
    )


@dataclass(slots=True)
class _ExecutionState:
    active: bool = True
    started: bool = False


class EvidencePublicationExecution:
    """Process-local native lease binding, never reconstructed from saved data."""

    __slots__ = ("saved", "direction", "pid", "_validate", "_state")

    def __init__(self, key, saved, direction, validate):
        if key is not _EXECUTION_KEY or direction not in {"finish", "rollback"}:
            raise TypeError("Evidence publication execution must be acquired live")
        for name, value in {
            "saved": saved,
            "direction": direction,
            "pid": os.getpid(),
            "_validate": validate,
            "_state": _ExecutionState(),
        }.items():
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        raise AttributeError("Evidence publication bindings are immutable")

    def __reduce__(self):
        raise TypeError("Evidence publication execution cannot be serialized")

    def _check(self):
        if not self._state.active or self.pid != os.getpid():
            raise ValueError("Evidence publication execution is no longer live")
        self._validate()

    def execute(self):
        self._check()
        if self._state.started:
            raise ValueError("Evidence execution started; explicit recovery required")
        observed = observe_evidence_publication(self.saved)
        self._state.started = True
        maximum = 2 * len(self.saved.to_dict()["files"])
        finish = maximum if self.direction == "finish" else 0
        while observed["progress"] != finish:
            self._check()
            if observe_evidence_publication(self.saved) != observed:
                raise ValueError(
                    "Evidence publication frontier changed before its effect"
                )
            before = observed["progress"]
            _move_metadata_step(
                self.saved, before, forward=self.direction == "finish", owner=self
            )
            observed = observe_evidence_publication(self.saved)
            if observed["progress"] != before + (
                1 if self.direction == "finish" else -1
            ):
                raise ValueError(
                    "Evidence publication effect did not advance one exact step"
                )
            self._check()
        return observed


def _start_execution(stack, saved, direction, validate):
    owner = EvidencePublicationExecution(_EXECUTION_KEY, saved, direction, validate)
    stack.callback(setattr, owner._state, "active", False)
    return owner


def publish_initial_selected_evidence(
    source,
    custody,
    *,
    recovery_root,
    expected_source_identity,
    acknowledge,
    timeout_seconds=1800,
):
    """Capture actual runs and publish only under this current canonical owner.

    No caller-supplied report, saved pass flag or historic lease can enter this
    path. Every original metadata inode is archived before replacement; no file
    is overwritten or automatically rolled back on failure.
    """
    if acknowledge is not True:
        raise ValueError("Evidence publication requires acknowledgement")
    if (
        type(source) is not SelectedHarnessSource
        or type(custody) is not _LifecycleRuntimeCustody
    ):
        raise TypeError("Current selected source and live lifecycle custody required")
    if expected_source_identity != source.identity:
        raise ValueError("Evidence publication acknowledgement differs")
    root, store = source.project_root, _root(Path(recovery_root))
    custody.snapshot(root)
    source.require_current()
    if store == root or root in store.parents or store in root.parents:
        raise ValueError("Evidence recovery store must be outside project ancestry")
    if _private_directory(store)[0] != root.lstat().st_dev:
        raise ValueError("Evidence recovery store crosses a filesystem")
    with _directory_access(store) as access:
        if _names(access.directory(())[0], 1):
            raise ValueError("Evidence recovery store is not empty")
    evidence = capture_selected_harness_evidence(
        source,
        expected_source_identity=source.identity,
        acknowledge=True,
        timeout_seconds=timeout_seconds,
    )
    if len(evidence.canonical_bytes) > _RECORD_BYTES:
        raise ValueError("Raw evidence exceeds its publication bound")
    payloads = _payloads(source, evidence)
    source.require_current()
    limits = RetainedProjectLimits(
        source.tree.limits.max_entries + _PAYLOAD_LIMITS.max_entries + 4096,
        max(source.tree.limits.max_file_bytes, _PAYLOAD_LIMITS.max_file_bytes),
        source.tree.limits.max_total_bytes + _PAYLOAD_LIMITS.max_total_bytes + 65536,
    )
    before = project_state(root, limits)
    source.require_current()
    phase, saved = "staging", None
    try:
        with ExitStack() as stack:
            access = stack.enter_context(_directory_access(store))
            parent = access.directory(())[0]
            if _names(parent, 1):
                raise ValueError("Evidence recovery store changed")
            for name in ("new", "old"):
                os.mkdir(name, mode=0o700, dir_fd=parent)
            rows = []
            for index, (name, raw) in enumerate(payloads):
                old = before["files"][name]
                if not stat.S_ISREG(old["physical"][2]) or old["physical"][6] != 1:
                    raise ValueError(
                        "Evidence target is not a singly owned regular file"
                    )
                physical = _write_file(
                    access.directory(("new",))[0], str(index), raw, old["mode"]
                )
                rows.append(
                    {
                        "path": name,
                        "old_physical": old["physical"],
                        "old_sha256": old["member"]["sha256"],
                        "new_physical": list(physical),
                        "new_sha256": hashlib.sha256(raw).hexdigest(),
                        "size": len(raw),
                    }
                )
            evidence_frame = _write_file(
                parent, "evidence.json", evidence.canonical_bytes, 0o600
            )
            document = {
                "schema": PUBLICATION_SCHEMA,
                "project_root": str(root),
                "store_root": str(store),
                "store_frames": {
                    name: list(
                        file_observation_stamp(
                            os.fstat(
                                access.directory(() if name == "." else (name,))[0]
                            )
                        )
                    )
                    for name in (".", "old", "new")
                },
                "limits": limits.to_dict(),
                "before": before,
                "runtime": [
                    item.to_dict() for item in custody.recovery_observations(root)
                ],
                "files": rows,
                "source_observation_identity": source.identity,
                "source_content_identity": source.tree.identity,
                "layout_identity": source.layout.layout_identity,
                "evidence_identity": evidence.identity,
                "evidence_frame": list(evidence_frame),
                "evidence_sha256": hashlib.sha256(evidence.canonical_bytes).hexdigest(),
                "qualified": False,
                "mutation_authorized": False,
            }
            if PUBLICATION_SCHEMA != LEGACY_PUBLICATION_SCHEMA:
                document["direction_history_limits"] = reserved_direction_policy()
            descriptor = os.open(
                "publication.json",
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=parent,
            )
            stack.callback(os.close, descriptor)
            _acquire(descriptor, store / "publication.json", timeout_seconds=0)
            stack.callback(_release, descriptor)
            os.fchmod(descriptor, 0o600)
            node = file_observation_stamp(os.fstat(descriptor))
            document["record_node"] = [node[i] for i in (0, 1, 2, 7, 8)]
            raw = canonical_json_bytes(document)
            if (
                len(raw) > _RECORD_BYTES
                or len(evidence.canonical_bytes) > _RECORD_BYTES
            ):
                raise ValueError("Evidence publication record exceeds its bound")
            for name in ("new", "old"):
                os.fsync(access.directory((name,))[0])
            physical = _fill_file(descriptor, parent, "publication.json", raw, 0o600)
            saved = SavedEvidencePublication(store / "publication.json", raw)
            os.fsync(parent)
            _sync_recovery_namespace(saved, custody.descriptor)

            def check():
                custody.snapshot(root)
                if os.path.lexists(store / "direction.json"):
                    raise ValueError(
                        "Evidence publication has recovery; "
                        "explicit current owner required"
                    )
                _current_record(saved, descriptor, physical)

            check()
            source.require_current()
            phase = "metadata-publication"
            observed = _start_execution(stack, saved, "finish", check).execute()
            current = capture_selected_harness_source(
                root, runtime_origin=source.runtime_origin
            )
            if current.tree != source.tree:
                raise ValueError("Retained source changed during evidence publication")
            check()
            return {
                "state": "evidence-published-awaiting-qualification",
                "record_path": str(saved.path),
                "record_identity": saved.identity,
                "observation": observed,
                "evidence_identity": evidence.identity,
                "qualified": False,
                "mutation_authorized": False,
            }
    except (OSError, ValueError, TypeError, CacheLockError) as exc:
        raise EvidencePublicationError(
            phase, store, None if saved is None else saved.identity
        ) from exc
