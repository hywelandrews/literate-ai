"""Passive immutable evidence-publication records and exact native frontiers."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from literate_ai.contracts import (
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectMember,
)

from .exclusive_file import file_observation_stamp
from .retained_layout_inventory import observe_original_retained_namespace
from .retained_layout_recovery import (
    _PAYLOAD_LIMITS,
    _RECORD_BYTES,
    _names,
    _private_directory,
    _read_file,
    _validate_runtime_observations,
)
from .retained_project_inputs import _directory_access, _root
from .selected_evidence_directions import (
    LEGACY_PUBLICATION_SCHEMA,
    PUBLICATION_SCHEMA,
    direction_policy,
    read_direction_history,
    validate_current_direction,
)

DIRECTION_SCHEMA = "literate-ai/selected-evidence-recovery-direction@1"
LIFT_PATH = ".literate/legacy-lift-shift.json"


def project_state(root, limits):
    """Hash the complete project twice and close native owner/link frames.

    Nothing is excluded as framework metadata. This guards the publication
    frontier, not retained-source admission; only validated Git administration
    remains outside the enclosing repository's complete namespace.
    """
    with _directory_access(root) as access:
        if access is None:
            raise ValueError("Evidence publication requires native descriptor access")
        original = observe_original_retained_namespace(root, limits)
        namespace = original.namespace
        modes = dict(namespace.modes)

        def frames():
            result = {
                name: list(file_observation_stamp(access.metadata(root / name)))
                for name, _ in namespace.stamps
            }
            result["."] = list(
                file_observation_stamp(os.fstat(access.directory(())[0]))
            )
            result[".git"] = (
                list(file_observation_stamp(access.metadata(root / ".git")))
                if os.path.lexists(root / ".git")
                else None
            )
            return result

        before = frames()
        if (
            observe_original_retained_namespace(root, limits) != original
            or frames() != before
        ):
            raise ValueError("Complete project changed during publication observation")
        return {
            "root": before["."],
            "git": before[".git"],
            "directories": {name: before[name] for name in namespace.directories},
            "files": {
                member.path: {
                    "member": member.to_dict(),
                    "physical": before[member.path],
                    "mode": modes[member.path],
                }
                for member in namespace.members
            },
        }


@dataclass(frozen=True, slots=True)
class SavedEvidencePublication:
    path: Path
    canonical_bytes: bytes

    def to_dict(self):
        return json.loads(self.canonical_bytes)

    @property
    def identity(self):
        return canonical_identity(self.to_dict()).uri


def _file(access, relative, maximum):
    parts = relative.split("/")
    try:
        raw, physical = _read_file(
            access.directory(tuple(parts[:-1]))[0], parts[-1], maximum
        )
    except FileNotFoundError:
        return None
    return {"physical": list(physical), "sha256": hashlib.sha256(raw).hexdigest()}


def _matches(value, physical, digest):
    return value == {"physical": physical, "sha256": digest}


def read_evidence_publication(store, *, project_root, expected_identity):
    root, store = _root(Path(project_root)), _root(Path(store))
    _private_directory(store)
    if store == root or root in store.parents or store in root.parents:
        raise ValueError("Evidence publication store must be outside project ancestry")
    with _directory_access(store) as access:
        raw, record_frame = _read_file(
            access.directory(())[0], "publication.json", _RECORD_BYTES
        )
    document = json.loads(raw)
    if (
        canonical_json_bytes(document) != raw
        or canonical_identity(document).uri != expected_identity
    ):
        raise ValueError("Evidence publication record hash differs")
    if (
        set(document)
        != {
            "schema",
            "record_node",
            "project_root",
            "store_root",
            "store_frames",
            "limits",
            "before",
            "runtime",
            "files",
            "source_observation_identity",
            "source_content_identity",
            "layout_identity",
            "evidence_identity",
            "evidence_frame",
            "evidence_sha256",
            "qualified",
            "mutation_authorized",
        }
        | (
            {"direction_history_limits"}
            if document.get("schema") == PUBLICATION_SCHEMA
            else set()
        )
        or document["schema"] not in {PUBLICATION_SCHEMA, LEGACY_PUBLICATION_SCHEMA}
        or document["qualified"] is not False
        or document["mutation_authorized"] is not False
    ):
        raise ValueError("Evidence publication record fields differ")
    if document["project_root"] != str(root) or document["store_root"] != str(store):
        raise ValueError("Evidence publication coordinates differ")
    if [record_frame[i] for i in (0, 1, 2, 7, 8)] != document["record_node"]:
        raise ValueError("Evidence publication record native identity changed")
    if stat.S_IMODE(record_frame[2]) != 0o600 or record_frame[7] != os.getuid():
        raise ValueError("Evidence publication record is not privately owned")
    if document["evidence_identity"] != "sha256:" + document["evidence_sha256"]:
        raise ValueError("Evidence publication raw report identity differs")
    direction_policy(document)
    _validate_runtime_observations(root, document["runtime"])
    RetainedProjectLimits.from_dict(document["limits"])
    rows = document["files"]
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= _PAYLOAD_LIMITS.max_entries
        or rows[-1]["path"] != LIFT_PATH
    ):
        raise ValueError("Evidence publication order is invalid")
    names = [row["path"] for row in rows]
    if len(names) != len(set(names)):
        raise ValueError("Evidence publication targets repeat")
    for row in rows:
        if set(row) != {
            "path",
            "old_physical",
            "old_sha256",
            "new_physical",
            "new_sha256",
            "size",
        }:
            raise ValueError("Evidence publication payload fields differ")
        for key in ("old_physical", "new_physical"):
            frame = row[key]
            if (
                not isinstance(frame, list)
                or len(frame) != 9
                or any(type(v) is not int or not 0 <= v < 2**64 for v in frame)
                or frame[4:6] != [0, 0]
                or not stat.S_ISREG(frame[2])
                or frame[6] != 1
            ):
                raise ValueError(
                    "Evidence publication requires exact regular-file frames"
                )
        old = document["before"]["files"].get(row["path"])
        if (
            old is None
            or old["physical"] != row["old_physical"]
            or old["member"]["sha256"] != row["old_sha256"]
        ):
            raise ValueError(
                "Evidence publication old target is not in the complete frontier"
            )
        if (
            type(row["size"]) is not int
            or not 0 <= row["size"] <= _PAYLOAD_LIMITS.max_file_bytes
            or row["new_physical"][3] != row["size"]
        ):
            raise ValueError("Evidence publication payload exceeds its bound")
        # Also enforces canonical portable relative coordinates and digest syntax.
        RetainedProjectMember(
            row["path"],
            row["size"],
            0o755 if row["new_physical"][2] & 0o111 else 0o644,
            row["new_sha256"],
            "retained",
        )
    if sum(row["size"] for row in rows) > _PAYLOAD_LIMITS.max_total_bytes:
        raise ValueError("Evidence publication total payload exceeds its bound")
    return SavedEvidencePublication(store / "publication.json", raw)


def _directory_identity(frame):
    """Compare directory node identity without entry-count-based st_nlink (APFS)."""
    return tuple(frame[:3]) + tuple(frame[7:])


def _comparable_project_state(state):
    git_frame = state["git"]
    return {
        "root": _directory_identity(state["root"]),
        "git": (
            _directory_identity(git_frame)
            if git_frame is not None and stat.S_ISDIR(git_frame[2])
            else git_frame
        ),
        "directories": {
            name: _directory_identity(frame)
            for name, frame in state["directories"].items()
        },
        "files": state["files"],
    }


def _positions(root, store, document):
    rows = document["files"]
    with _directory_access(root) as project, _directory_access(store) as private:
        frames = {
            name: list(
                file_observation_stamp(
                    os.fstat(private.directory(() if name == "." else (name,))[0])
                )
            )
            for name in (".", "old", "new")
        }
        if any(
            _directory_identity(frames[name])
            != _directory_identity(document["store_frames"][name])
            for name in (".", "old", "new")
        ):
            raise ValueError("Evidence publication private directory changed")
        policy = direction_policy(document)
        actual_names = _names(private.directory(())[0], 5 + policy["maximum_records"])
        history = read_direction_history(private, document, actual_names)
        allowed = {
            "old",
            "new",
            "publication.json",
            "evidence.json",
            "runtime-owner.json",
        } | {entry["name"] for entry in history}
        if (
            not {"old", "new", "publication.json", "evidence.json"}.issubset(
                actual_names
            )
            or actual_names - allowed
        ):
            raise ValueError("Evidence publication store has unknown members")
        primary, hint = document["runtime"]
        if not _matches(
            _file(project, primary["path"], 1), primary["physical"], primary["sha256"]
        ):
            raise ValueError("Evidence publication canonical primary changed")
        live_hint = _file(project, hint["path"], 65536)
        archived_hint = _file(private, "runtime-owner.json", 65536)
        if (
            live_hint is not None
            and _matches(live_hint, hint["physical"], hint["sha256"])
            and archived_hint is None
        ):
            runtime_position = "project"
        elif live_hint is None and archived_hint is None:
            runtime_position = "absent"
        elif live_hint is None and _matches(
            archived_hint, hint["physical"], hint["sha256"]
        ):
            runtime_position = "archived"
        else:
            raise ValueError(
                "Evidence publication runtime diagnostic has foreign state"
            )
        if not _matches(
            _file(private, "evidence.json", _RECORD_BYTES),
            document["evidence_frame"],
            document["evidence_sha256"],
        ):
            raise ValueError("Evidence publication raw run evidence changed")
        statuses = []
        old_names, new_names = set(), set()
        for index, row in enumerate(rows):
            name = str(index)
            current = _file(project, row["path"], _PAYLOAD_LIMITS.max_file_bytes)
            old = _file(private, "old/" + name, _PAYLOAD_LIMITS.max_file_bytes)
            new = _file(private, "new/" + name, _PAYLOAD_LIMITS.max_file_bytes)
            if old is not None:
                old_names.add(name)
            if new is not None:
                new_names.add(name)
            if (
                _matches(current, row["old_physical"], row["old_sha256"])
                and old is None
                and _matches(new, row["new_physical"], row["new_sha256"])
            ):
                statuses.append("untouched")
            elif (
                current is None
                and _matches(old, row["old_physical"], row["old_sha256"])
                and _matches(new, row["new_physical"], row["new_sha256"])
            ):
                statuses.append("retired")
            elif (
                _matches(current, row["new_physical"], row["new_sha256"])
                and _matches(old, row["old_physical"], row["old_sha256"])
                and new is None
            ):
                statuses.append("published")
            else:
                raise ValueError(
                    "Evidence publication has a foreign or changed payload"
                )
        if (
            _names(private.directory(("old",))[0], len(rows)) != old_names
            or _names(private.directory(("new",))[0], len(rows)) != new_names
        ):
            raise ValueError("Evidence publication private payload membership changed")
        direction = (
            None
            if not history
            else {key: history[-1][key] for key in ("raw", "physical")}
        )
        record_raw, record_frame = _read_file(
            private.directory(())[0], "publication.json", _RECORD_BYTES
        )
        result = {
            "statuses": statuses,
            "runtime_position": runtime_position,
            "direction": direction,
            "record_frame": list(record_frame),
            "record_sha256": hashlib.sha256(record_raw).hexdigest(),
        }
        if document["schema"] == PUBLICATION_SCHEMA:
            result["direction_history"] = history
        return result


def observe_evidence_publication(saved):
    """Observe one exact forward prefix without qualification or effect authority."""
    document = saved.to_dict()
    root, store = _root(Path(document["project_root"])), _root(saved.path.parent)
    current_saved = read_evidence_publication(
        store, project_root=root, expected_identity=saved.identity
    )
    if current_saved != saved:
        raise ValueError("Evidence publication record changed")
    opening = _positions(root, store, document)
    progress, ended = 0, False
    for status in opening["statuses"]:
        if status == "published" and not ended:
            progress += 2
        elif status == "retired" and not ended:
            progress += 1
            ended = True
        elif status == "untouched":
            ended = True
        else:
            raise ValueError("Evidence publication is not one causal prefix")
    validate_current_direction(document, opening.get("direction_history", []), progress)
    expected = copy.deepcopy(document["before"])
    for row, status in zip(document["files"], opening["statuses"], strict=True):
        if status == "retired":
            expected["files"].pop(row["path"])
        elif status == "published":
            frame = row["new_physical"]
            member = RetainedProjectMember(
                row["path"],
                row["size"],
                0o755 if frame[2] & 0o111 else 0o644,
                row["new_sha256"],
                "retained",
            )
            expected["files"][row["path"]] = {
                "member": member.to_dict(),
                "physical": frame,
                "mode": stat.S_IMODE(frame[2]),
            }
    if opening["runtime_position"] != "project":
        expected["files"].pop(document["runtime"][1]["path"])
    actual = project_state(root, RetainedProjectLimits.from_dict(document["limits"]))
    if _comparable_project_state(actual) != _comparable_project_state(expected):
        raise ValueError("Complete project changed outside the evidence frontier")
    if _positions(root, store, document) != opening:
        raise ValueError("Evidence publication changed during closing project hashes")
    return {
        **opening,
        "progress": progress,
        "project_identity": canonical_identity(actual).uri,
        "qualified": False,
        "mutation_authorized": False,
    }


def observation_identity(value):
    return canonical_identity(value).uri


def core_identity(value):
    return canonical_identity(
        {
            key: item
            for key, item in value.items()
            if key not in {"direction", "direction_history"}
        }
    ).uri


def expected_direction_bytes(saved, observed, direction):
    if saved.to_dict()["schema"] == PUBLICATION_SCHEMA:
        from .selected_evidence_directions import direction_candidate

        return direction_candidate(saved, observed, direction)[1]
    if direction not in {"finish", "rollback"}:
        raise ValueError("Evidence recovery direction is invalid")
    current = observed["direction"]
    if current is not None:
        raw = bytes.fromhex(current["raw"])
        try:
            document = json.loads(raw)
        except (ValueError, UnicodeError):
            document = None
        if document is not None:
            if (
                set(document)
                != {
                    "schema",
                    "record_identity",
                    "direction",
                    "starting_observation_identity",
                    "node",
                }
                or document["schema"] != DIRECTION_SCHEMA
                or document["record_identity"] != saved.identity
                or document["node"] != [current["physical"][i] for i in (0, 1, 2, 7, 8)]
                or document["direction"] != direction
                or canonical_json_bytes(document) != raw
            ):
                raise ValueError("Evidence recovery already has another direction")
            return raw
    expected = canonical_json_bytes(
        {
            "schema": DIRECTION_SCHEMA,
            "record_identity": saved.identity,
            "direction": direction,
            "starting_observation_identity": core_identity(observed),
            "node": None
            if current is None
            else [current["physical"][i] for i in (0, 1, 2, 7, 8)],
        }
    )
    if current is not None and not expected.startswith(bytes.fromhex(current["raw"])):
        raise ValueError("Evidence recovery direction stage is not the expected prefix")
    return expected
