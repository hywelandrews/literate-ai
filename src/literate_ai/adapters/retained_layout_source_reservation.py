"""Durable private source-placement preparation, before original-source effects.

Only a live lease scope can publish this reservation and account for its exact
new node. Historical plan/record bytes cannot restore that publisher. This
module stages directory geometry, not retained file bytes, and performs no
project source move, cleanup, rollback or qualification.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import secrets
import stat
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.contracts.identity import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)

from .exclusive_directory import publish_directory_exclusive
from .repository_orchestration import _worktree
from .retained_layout_recovery import (
    _RECORD_BYTES,
    _file_stamp,
    _fill_file,
    _names,
    _node,
    _open_directory,
    _private_directory,
    _read_file,
    _write_file,
    read_layout_recovery_intent,
)
from .retained_layout_recovery_custody import _pin
from .retained_layout_recovery_plan import (
    _original,
    _parents,
    _read_action,
    plan_initial_layout_recovery,
)
from .retained_layout_source_custody import acquire_initial_source_custody
from .retained_layout_source_plan import (
    InitialSourcePlacementPlan,
    _declaration,
    _geometry,
    _intent_physical,
    plan_initial_source_placement,
)
from .retained_project_inputs import _directory_access, _root

_SCHEMA = "literate-ai/initial-source-placement-reservation@1"
_KEY = object()


@dataclass(frozen=True, slots=True)
class StoredSourcePlacementReservation:
    path: Path
    identity: str
    canonical_bytes: bytes
    physical: tuple[int, ...]
    plan: InitialSourcePlacementPlan

    def to_dict(self):
        return json.loads(self.canonical_bytes)


def _git(root):
    try:
        node = (root / ".git").lstat()
    except FileNotFoundError:
        return None
    if not (stat.S_ISDIR(node.st_mode) or stat.S_ISREG(node.st_mode)):
        raise ValueError("Source preparation found redirected Git administration")
    result = {
        "node": (node.st_dev, node.st_ino, node.st_mode, node.st_uid, node.st_gid)
    }
    if stat.S_ISREG(node.st_mode):
        with _directory_access(root) as access:
            raw, physical = _read_file(access.directory(())[0], ".git", 65536)
            result.update(
                marker_physical=physical, marker_sha256=hashlib.sha256(raw).hexdigest()
            )
    _worktree(root)
    return result


def _forest_spec(plan):
    if plan["physical"]["destination"]["state"] == "retain-root":
        return None
    missing = plan["physical"]["destination"]["missing_directories"]
    if not missing or plan["physical"]["destination"]["state"] != "absent":
        raise ValueError("Source forest requires the reviewed absent destination")
    target = missing[0]
    result = {}
    rows = [
        {"target": row["path"], "mode": row["mode"]}
        for row in plan["geometry"]["new_ancestors"]
    ] + plan["geometry"]["directory_clones"]
    for row in rows:
        name = row["target"]
        if name != target and not name.startswith(target + "/"):
            raise ValueError("Source clone is outside its destination forest")
        relative = "." if name == target else name[len(target) + 1 :]
        if relative in result:
            raise ValueError("Source forest has duplicate directories")
        result[relative] = {k: row[k] for k in ("mode", "uid", "gid") if k in row}
    if "." not in result or any(
        name != "." and (name.rpartition("/")[0] or ".") not in result
        for name in result
    ):
        raise ValueError("Source forest geometry is incomplete")
    return target, result


def _directory_mode(descriptor, row):
    node = os.fstat(descriptor)
    uid, gid = row.get("uid", node.st_uid), row.get("gid", node.st_gid)
    if (node.st_uid, node.st_gid) != (uid, gid):
        os.fchown(descriptor, uid, gid)
    os.fchmod(descriptor, row["mode"])
    node = os.fstat(descriptor)
    if (stat.S_IMODE(node.st_mode), node.st_uid, node.st_gid) != (
        row["mode"],
        uid,
        gid,
    ):
        raise ValueError("Source directory mode or ownership differs")


def _forest_observation(path, specification):
    result = []
    with _directory_access(path) as access:
        children = {name: set() for name in specification}
        for name in specification:
            if name != ".":
                parent, _, leaf = name.rpartition("/")
                children[parent or "."].add(leaf)
        for name in sorted(specification, key=lambda n: (n.count("/"), n)):
            descriptor = access.directory(
                () if name == "." else tuple(name.split("/"))
            )[0]
            if _names(descriptor, 100000) != children[name]:
                raise ValueError("Source forest membership differs")
            node = _file_stamp(os.fstat(descriptor))
            wanted = specification[name]
            if (
                not stat.S_ISDIR(node[2])
                or stat.S_IMODE(node[2]) != wanted["mode"]
                or ("uid" in wanted and node[7] != wanted["uid"])
                or ("gid" in wanted and node[8] != wanted["gid"])
            ):
                raise ValueError("Source forest node differs")
            result.append({"path": name, "physical": node})
        access.require_current()
    return result


def _prepare_forest(stage, descriptor, specification):
    if specification is None:
        return None
    target, spec = specification
    os.mkdir("forest", mode=0o700, dir_fd=descriptor)
    forest = stage / "forest"
    root_fd = _open_directory(descriptor, "forest")
    try:
        _directory_mode(root_fd, spec["."])
    finally:
        os.close(root_fd)
    with _directory_access(forest) as access:
        for name in sorted(
            (name for name in spec if name != "."), key=lambda n: (n.count("/"), n)
        ):
            parts = name.split("/")
            parent = access.directory(tuple(parts[:-1]))[0]
            os.mkdir(parts[-1], mode=0o700, dir_fd=parent)
            child = _open_directory(parent, parts[-1])
            try:
                _directory_mode(child, spec[name])
            finally:
                os.close(child)
        for name in sorted(spec, key=lambda n: (n.count("/"), n), reverse=True):
            os.fsync(access.directory(() if name == "." else tuple(name.split("/")))[0])
        access.require_current()
    return {"target": target, "directories": _forest_observation(forest, spec)}


def _extras(root, intent, plan):
    current = plan_initial_layout_recovery(
        root, intent.path, expected_intent_identity=intent.identity, direction="finish"
    )
    document = plan.to_dict()
    if current.identity != document["metadata_observation_identity"]:
        raise ValueError("Metadata observation changed before source staging")
    known = {row["path"] for row in document["physical"]["nodes"]}
    names = {row["path"] for row in intent.to_dict()["metadata"]}
    names.update(
        row["path"] for row in document["runtime"] if row["state"] == "matching"
    )
    names.update(_parents(names))
    with _directory_access(root) as access:
        result = [
            {"path": name, "physical": _file_stamp(access.metadata(root / name))}
            for name in sorted(names - known)
        ]
        access.require_current()
    return result


def _validate_plan(root, intent, plan):
    d = plan.to_dict()
    original = _original(intent.to_dict()["source"])
    declaration = _declaration(intent)
    if (
        d["schema"] != "literate-ai/initial-source-placement-plan@1"
        or d["project_root"] != str(root)
        or d["intent_path"] != str(intent.path)
        or d["intent_identity"] != intent.identity
        or d["intent_physical"] != list(_intent_physical(intent))
        or d["layout_identity"] != declaration.identity
        or d["blocked_reasons"]
        or d["original_observation_identity"] != original.namespace.identity
    ):
        raise ValueError("Stored source plan bindings differ")
    rows = d["physical"]["nodes"]
    nodes = {row["path"]: row["physical"] for row in rows}
    before = dict(original.namespace.stamps)
    if (
        len(nodes) != len(rows)
        or set(nodes) != set(before)
        or d["physical"]["unobserved_count"]
    ):
        raise ValueError("Stored source plan namespace differs")
    geometry = _geometry(
        original,
        declaration,
        tuple(row["path"] for row in intent.to_dict()["metadata"]),
        tuple(row["path"] for row in d["runtime"]),
        d["physical"],
    )
    if geometry != d["geometry"]:
        raise ValueError("Stored source plan move geometry differs")
    # Metadata/runtime publication already changed these original parent
    # directories, including when root placement has no source-move geometry.
    mutable = _parents(
        (
            *(row["path"] for row in intent.to_dict()["metadata"]),
            *(row["path"] for row in d["runtime"]),
        )
    )
    for name, node in nodes.items():
        if (
            len(node) != 9
            or any(type(x) is not int or x < 0 for x in node)
            or tuple(node[:3] if name in mutable else node[:7])
            != tuple(before[name][:3] if name in mutable else before[name])
        ):
            raise ValueError("Stored source plan physical source differs")
    if tuple(d["physical"]["root"][:3]) != original.namespace.root_stamp[:3]:
        raise ValueError("Stored source plan root differs")
    action_path = intent.path.parent / (
        "action-" + ContentIdentity.parse_uri(intent.identity).digest
    )
    action, observed = _read_action(action_path, root, intent, original)
    if canonical_json_bytes(observed) != canonical_json_bytes(d["metadata_action"]):
        raise ValueError("Stored source metadata action differs")
    return action


def read_source_placement_reservation(
    project_root: Path, path: Path, *, expected_identity: str
) -> StoredSourcePlacementReservation:
    """Read immutable historical data; current source/forest ownership is untested."""
    root, path = _root(Path(project_root)), _root(Path(path))
    parent_node, node = _private_directory(path.parent), _private_directory(path)
    with _directory_access(path) as access:
        descriptor = access.directory(())[0]
        raw, physical = _read_file(descriptor, "source.json", _RECORD_BYTES)
        document = json.loads(raw)
        fields = {
            "schema",
            "project_root",
            "intent_path",
            "intent_identity",
            "source_plan_identity",
            "record_node",
            "reservation_node",
            "store_node",
            "plan_physical",
            "extra_project_nodes",
            "git_administration",
            "forest",
        }
        if (
            not isinstance(document, dict)
            or set(document) != fields
            or document["schema"] != _SCHEMA
            or canonical_json_bytes(document) != raw
            or canonical_identity(document).uri != expected_identity
            or document["project_root"] != str(root)
            or tuple(document["record_node"]) != physical[:3]
            or tuple(document["reservation_node"]) != node
            or tuple(document["store_node"]) != parent_node
            or physical[7] != os.getuid()
            or stat.S_IMODE(physical[2]) != 0o600
        ):
            raise ValueError("Source reservation record identity or node differs")
        plan_raw, plan_physical = _read_file(descriptor, "plan.json", _RECORD_BYTES)
        plan_data = json.loads(plan_raw)
        if (
            canonical_json_bytes(plan_data) != plan_raw
            or canonical_identity(plan_data).uri != document["source_plan_identity"]
            or tuple(document["plan_physical"]) != plan_physical
            or plan_physical[7] != os.getuid()
            or stat.S_IMODE(plan_physical[2]) != 0o600
        ):
            raise ValueError("Source reservation plan bytes or node differ")
        plan = InitialSourcePlacementPlan(document["source_plan_identity"], plan_raw)
        intent = read_layout_recovery_intent(
            Path(document["intent_path"]),
            project_root=root,
            expected_identity=document["intent_identity"],
        )
        if path != Path(plan_data["reservation_path"]) or path != intent.path.parent / (
            "source-place-" + ContentIdentity.parse_uri(intent.identity).digest
        ):
            raise ValueError("Source reservation coordinate differs")
        metadata_action = _validate_plan(root, intent, plan)
        spec = _forest_spec(plan_data)
        forest = document["forest"]
        if (spec is None) != (forest is None):
            raise ValueError("Source reservation forest differs")
        if spec is not None:
            target, wanted = spec
            if (
                not isinstance(forest, dict)
                or set(forest) != {"target", "directories"}
                or forest["target"] != target
                or {row["path"] for row in forest["directories"]} != set(wanted)
                or len(forest["directories"]) != len(wanted)
            ):
                raise ValueError("Source reservation forest geometry differs")
            for row in forest["directories"]:
                physical_dir = row["physical"]
                rule = wanted[row["path"]]
                if (
                    len(physical_dir) != 9
                    or any(type(x) is not int or x < 0 for x in physical_dir)
                    or not stat.S_ISDIR(physical_dir[2])
                    or physical_dir[0] != node[0]
                    or stat.S_IMODE(physical_dir[2]) != rule["mode"]
                    or ("uid" in rule and physical_dir[7] != rule["uid"])
                    or ("gid" in rule and physical_dir[8] != rule["gid"])
                ):
                    raise ValueError("Source reservation forest frame differs")
        originals = {row["path"] for row in plan_data["physical"]["nodes"]}
        names = {row["path"] for row in intent.to_dict()["metadata"]}
        names.update(
            row["path"] for row in plan_data["runtime"] if row["state"] == "matching"
        )
        expected_extra = (names | _parents(names)) - originals
        extra = {
            row["path"]: row["physical"] for row in document["extra_project_nodes"]
        }
        if (
            len(extra) != len(document["extra_project_nodes"])
            or set(extra) != expected_extra
        ):
            raise ValueError("Source reservation additional namespace differs")
        for values in extra.values():
            if len(values) != 9 or any(type(x) is not int or x < 0 for x in values):
                raise ValueError("Source reservation additional physical frame differs")
        for entry in metadata_action["metadata"]:
            actual = tuple(extra[entry["path"]])
            expected = tuple(entry["physical"])
            if actual != expected:
                raise ValueError("Source reservation metadata file frame differs")
        for entry in plan_data["runtime"]:
            if entry["state"] == "matching" and tuple(extra[entry["path"]]) != tuple(
                entry["physical"]
            ):
                raise ValueError("Source reservation runtime file frame differs")
        for group in metadata_action["groups"]:
            for row in group["directories"]:
                name = (
                    group["path"]
                    if row["path"] == "."
                    else group["path"] + "/" + row["path"]
                )
                actual, expected = tuple(extra[name]), tuple(row["physical"])
                if actual != expected:
                    raise ValueError(
                        "Source reservation metadata directory frame differs"
                    )
        members = _names(descriptor, 4)
        allowed = {"plan.json", "source.json"} | (
            {"forest"} if forest is not None else set()
        )
        if not {"plan.json", "source.json"} <= members or members - allowed:
            raise ValueError("Source reservation has foreign members")
        closing, closing_physical = _read_file(descriptor, "source.json", _RECORD_BYTES)
        again, again_physical = _read_file(descriptor, "plan.json", _RECORD_BYTES)
        if (
            closing != raw
            or closing_physical != physical
            or again != plan_raw
            or again_physical != plan_physical
        ):
            raise ValueError("Source reservation changed while reading")
        access.require_current()
    return StoredSourcePlacementReservation(
        path, expected_identity, raw, physical, plan
    )


@dataclass(slots=True)
class _ActionState:
    active: bool = True
    started: bool = False


class PreparedSourcePlacement:
    __slots__ = (
        "root",
        "custody",
        "stored",
        "pid",
        "_pins",
        "_reservation_physical",
        "_state",
    )

    def __init__(self, key, root, custody, stored, pins, reservation_physical):
        if key is not _KEY:
            raise TypeError("Source reservation ownership must be published live")
        for name, value in {
            "root": root,
            "custody": custody,
            "stored": stored,
            "pid": os.getpid(),
            "_pins": tuple(pins),
            "_reservation_physical": reservation_physical,
            "_state": _ActionState(),
        }.items():
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        raise AttributeError("Source reservation bindings are immutable")

    def __reduce__(self):
        raise TypeError("Live source reservation cannot be serialized")

    def _check_pins(self):
        if not self._state.active or self.pid != os.getpid():
            raise ValueError("Source reservation owner is no longer live")
        self.custody._check_pins()
        for access, descriptor, name, expected, content in self._pins:
            raw, physical = _read_file(access.directory(())[0], name, _RECORD_BYTES)
            if (
                raw != content
                or physical != expected
                or _file_stamp(os.fstat(descriptor)) != expected
            ):
                raise ValueError("Source reservation record lease changed")
            access.require_current()

    def observe(self):
        from .retained_layout_source_observation import observe_source_placement

        self._check_pins()
        observed = observe_source_placement(self.root, self.stored)
        self._check_pins()
        return observed

    def place_all(self):
        """Place the recorded source once under this live original publisher.

        Failed attempts retain every current node. Historical observations do
        not restore this scope; explicit recovery remains a separate operation.
        Completion here establishes no qualified receipt or consumer acceptance.
        """
        from .exclusive_source_entry import move_source_entry_exclusive

        if self._state.started:
            raise ValueError(
                "Source placement already started; explicit recovery required"
            )
        require_source_recovery_capacity = load_symbol(
            "literate_ai.adapters.retained_layout_source_capacity",
            "require_source_recovery_capacity",
        )

        self.revalidate()
        require_source_recovery_capacity(self.stored)
        self._state.started = True
        plan, record = self.stored.plan.to_dict(), self.stored.to_dict()
        observed = self.observe().to_dict()
        forest = record["forest"]
        if forest is not None:
            nodes = {row["path"]: tuple(row["physical"]) for row in observed["nodes"]}
            target = forest["target"]
            parent = target.rpartition("/")[0] or "."
            self._check_pins()
            move_source_entry_exclusive(
                self.stored.path / "forest",
                self.root / target,
                expected_source=tuple(
                    next(
                        row["physical"]
                        for row in forest["directories"]
                        if row["path"] == "."
                    )
                ),
                expected_source_parent=tuple(record["reservation_node"]),
                expected_destination_parent=nodes[parent][:3],
            )
            observed = self.observe().to_dict()
        for index, row in enumerate(plan["geometry"]["moves"]):
            if observed["moved_count"] != index:
                raise ValueError("Source placement moved outside its live operation")
            nodes = {
                entry["path"]: tuple(entry["physical"]) for entry in observed["nodes"]
            }
            before, after = row["source"], row["target"]
            node = nodes[before]
            identity = None
            if row["kind"] != "directory":
                intent = read_layout_recovery_intent(
                    self.custody.intent_path,
                    project_root=self.root,
                    expected_identity=plan["intent_identity"],
                )
                original = _original(intent.to_dict()["source"])
                identity = "sha256:" + next(
                    member.sha256
                    for member in original.namespace.members
                    if member.path == before
                )
            self._check_pins()
            move_source_entry_exclusive(
                self.root / before,
                self.root / after,
                expected_source=node,
                expected_source_parent=nodes[before.rpartition("/")[0] or "."][:3],
                expected_destination_parent=nodes[after.rpartition("/")[0] or "."][:3],
                expected_identity=identity,
            )
            observed = self.observe().to_dict()
        result = self.observe()
        if not result.to_dict()["complete"]:
            raise ValueError("Source placement did not close completely")
        return result

    def revalidate(self):
        self._check_pins()
        current = read_source_placement_reservation(
            self.root, self.stored.path, expected_identity=self.stored.identity
        )
        if (
            current != self.stored
            or _file_stamp(self.stored.path.lstat()) != self._reservation_physical
        ):
            raise ValueError("Source reservation node or records changed")
        plan = self.stored.plan.to_dict()
        observed = plan_initial_source_placement(
            self.root,
            self.custody.intent_path,
            expected_intent_identity=plan["intent_identity"],
            expected_layout_identity=plan["layout_identity"],
        ).to_dict()
        if observed["physical"]["reservation"] != list(self._reservation_physical):
            raise ValueError("Published source reservation is no longer exact")
        observed["physical"]["reservation"] = None
        observed["blocked_reasons"] = [
            reason
            for reason in observed["blocked_reasons"]
            if reason != "source-placement-reservation-exists"
        ]
        if observed != plan:
            raise ValueError("Prepared source world changed")
        forest = self.stored.to_dict()["forest"]
        if forest is not None:
            spec = _forest_spec(plan)[1]
            if canonical_json_bytes(
                _forest_observation(self.stored.path / "forest", spec)
            ) != canonical_json_bytes(forest["directories"]):
                raise ValueError("Prepared source forest changed")
        if canonical_json_bytes(_git(self.root)) != canonical_json_bytes(
            self.stored.to_dict()["git_administration"]
        ):
            raise ValueError("Git administration changed during source preparation")
        self._check_pins()


@contextmanager
def acquire_source_placement_reservation(
    project_root: Path,
    intent_path: Path,
    *,
    plan: InitialSourcePlacementPlan,
    expected_plan_identity: str,
    acknowledge: bool,
):
    """Stage and publish one durable reservation, leaving project nodes exact."""
    with acquire_initial_source_custody(
        project_root,
        intent_path,
        plan=plan,
        expected_plan_identity=expected_plan_identity,
        acknowledge=acknowledge,
    ) as custody:
        root = custody.root
        document = plan.to_dict()
        intent = read_layout_recovery_intent(
            custody.intent_path,
            project_root=root,
            expected_identity=document["intent_identity"],
        )
        store = intent.path.parent
        store_node = _private_directory(store)
        if store_node[0] != root.stat().st_dev:
            raise OSError(errno.EXDEV, "Source reservation requires one filesystem")
        destination = Path(document["reservation_path"])
        specification = _forest_spec(document)
        extra = _extras(root, intent, plan)
        git = _git(root)
        custody.revalidate()
        with ExitStack() as stack:
            access = stack.enter_context(_directory_access(store))
            parent = access.directory(())[0]
            name = "source-prepare-" + secrets.token_hex(12)
            stage = store / name
            os.mkdir(name, mode=0o700, dir_fd=parent)
            descriptor = _open_directory(parent, name)
            stack.callback(os.close, descriptor)
            node = _private_directory(stage)
            forest = _prepare_forest(stage, descriptor, specification)
            plan_physical = _write_file(
                descriptor, "plan.json", plan.canonical_bytes, 0o600
            )
            record_fd = os.open(
                "source.json",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=descriptor,
            )
            stack.callback(os.close, record_fd)
            os.fchmod(record_fd, 0o600)
            record = {
                "schema": _SCHEMA,
                "project_root": str(root),
                "intent_path": str(intent.path),
                "intent_identity": intent.identity,
                "source_plan_identity": plan.identity,
                "record_node": _node(os.fstat(record_fd)),
                "reservation_node": node,
                "store_node": store_node,
                "plan_physical": plan_physical,
                "extra_project_nodes": extra,
                "git_administration": git,
                "forest": forest,
            }
            raw = canonical_json_bytes(record)
            if len(raw) > _RECORD_BYTES:
                raise ValueError("Source reservation record exceeds its byte bound")
            _fill_file(record_fd, descriptor, "source.json", raw, 0o600)
            os.fsync(descriptor)
            custody.revalidate()
            access.require_current()
            publish_directory_exclusive(
                stage, destination, expected_source=node, expected_parent=store_node
            )
            os.fsync(parent)
            stored = read_source_placement_reservation(
                root, destination, expected_identity=canonical_identity(record).uri
            )
            pins = [
                _pin(
                    stack,
                    destination / "plan.json",
                    expected_physical=plan_physical,
                    expected_identity=plan.identity,
                ),
                _pin(
                    stack,
                    destination / "source.json",
                    expected_physical=stored.physical,
                    expected_identity=stored.identity,
                ),
            ]
            owner = PreparedSourcePlacement(
                _KEY, root, custody, stored, pins, _file_stamp(destination.lstat())
            )
            try:
                owner.revalidate()
                yield owner
            finally:
                owner._state.active = False
