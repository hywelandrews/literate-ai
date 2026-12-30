"""Current selected source partition for pending harness evidence renewal.

Only actual declared framework files and validated runtime provenance are omitted.
The initial source record restores directory roles; it never limits future inputs
to an old file list. This observation grants no execution or qualification.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from literate_ai.contracts import ProjectInitializationBaseline
from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectManifest,
)

from .harness_complete_tree import CompleteHarnessTree, parents
from .lifecycle_lock import project_lifecycle_lock_path
from .project_initialization import INITIALIZATION_BASELINE_FILE
from .retained_layout import RETAINED_LAYOUT_PATH, resolve_structural_layout
from .retained_layout_inventory import (
    _ORIGINAL_NAMESPACE_SCOPE,
    observe_retained_layout_namespace,
)
from .retained_layout_recovery import _PAYLOAD_LIMITS, _read_file
from .retained_project_inputs import _directory_access, _root

INITIAL_RETAINED_SOURCE_PATH = ".literate/initial-retained-source.json"
_LIFT_SHIFT_PATH = ".literate/legacy-lift-shift.json"
_KEY = object()


def _initial_tree(value):
    if (
        not isinstance(value, dict)
        or set(value)
        != {
            "schema",
            "content_identity",
            "layout_identity",
            "limits",
            "root_mode",
            "manifest",
            "empty_roots",
            "empty_directories",
            "modes",
            "directory_geometry",
            "qualified",
        }
        or value["schema"] != "literate-ai/initial-retained-source@1"
        or value["qualified"] is not False
    ):
        raise ValueError("Initial retained source snapshot fields differ")
    if value["layout_identity"] != _ORIGINAL_NAMESPACE_SCOPE:
        raise ValueError("Initial retained source snapshot has another namespace scope")
    limits = RetainedProjectLimits.from_dict(value["limits"])
    manifest = (
        None
        if value["manifest"] is None
        else RetainedProjectManifest.from_dict(value["manifest"])
    )
    if manifest is not None and (
        manifest.limits != limits
        or value["empty_roots"] != []
        or value["empty_directories"] != []
        or manifest.to_dict() != value["manifest"]
    ):
        raise ValueError("Initial retained source manifest disagrees")
    tree = CompleteHarnessTree(
        limits,
        value["root_mode"],
        () if manifest is None else manifest.members,
        tuple(value["empty_directories"]) if manifest is None else manifest.directories,
        tuple(tuple(row) for row in value["modes"]),
    )
    if manifest is None and list(tree.roots) != value["empty_roots"]:
        raise ValueError("Initial retained empty roots disagree")
    exact_modes = dict(tree.modes)
    geometry = [
        [".", tree.root_mode],
        *[[path, exact_modes[path]] for path in tree.directories],
    ]
    if value["directory_geometry"] != geometry:
        raise ValueError("Initial retained directory geometry differs")
    content = {
        "kind": "retained-layout-namespace-content",
        "layout_identity": value["layout_identity"],
        "limits": value["limits"],
        "root_mode": tree.root_mode,
        "manifest": value["manifest"],
        "empty_roots": value["empty_roots"],
        "empty_directories": value["empty_directories"],
        "modes": value["modes"],
    }
    if canonical_identity(content).uri != value["content_identity"]:
        raise ValueError("Initial retained source content hash differs")
    return tree


def _metadata(access):
    values, frames = {}, []
    prefix = ""
    try:
        initial_raw, _ = _read_file(
            access.directory(("litai", ".literate"))[0],
            "initialization-baseline.json",
            _PAYLOAD_LIMITS.max_file_bytes,
        )
        prefix = "litai/"
    except FileNotFoundError:
        initial_raw, _ = _read_file(
            access.directory((".literate",))[0],
            "initialization-baseline.json",
            _PAYLOAD_LIMITS.max_file_bytes,
        )
    names = [
        prefix + INITIALIZATION_BASELINE_FILE,
        prefix + INITIAL_RETAINED_SOURCE_PATH,
        prefix + _LIFT_SHIFT_PATH,
        prefix + RETAINED_LAYOUT_PATH,
    ]
    # These are freshness inputs, never source exclusions. Bind actual current
    # initialized authority outside directory implementations as well as at root.
    initial = ProjectInitializationBaseline.from_dict(json.loads(initial_raw))
    names = sorted(set(names) | {item.path for item in initial.files})
    if len(names) > _PAYLOAD_LIMITS.max_entries:
        raise ValueError("Selected authority freshness exceeds its entry bound")
    total = 0
    for name in names:
        parts = name.split("/")
        raw, physical = _read_file(
            access.directory(tuple(parts[:-1]))[0],
            parts[-1],
            _PAYLOAD_LIMITS.max_file_bytes,
        )
        values[name] = raw
        if prefix and name.startswith(prefix):
            values.setdefault(name.removeprefix(prefix), raw)
        total += len(raw)
        if total > _PAYLOAD_LIMITS.max_total_bytes:
            raise ValueError("Selected authority freshness exceeds its byte bound")
        frames.append((name, physical, hashlib.sha256(raw).hexdigest()))
    return values, tuple(frames)


def _retained_tree(namespace, initial):
    if not any(member.role == "framework" for member in namespace.members):
        return CompleteHarnessTree(
            initial.limits,
            stat.S_IMODE(namespace.root_stamp[2]),
            namespace.members,
            namespace.directories,
            namespace.modes,
        )
    retained = tuple(
        member for member in namespace.members if member.role == "retained"
    )
    framework_parents = parents(
        member.path for member in namespace.members if member.role == "framework"
    )
    original_directories = set(initial.directories)
    directories = {
        path
        for path in namespace.directories
        if path not in framework_parents or path in original_directories
    }
    directories |= parents((*directories, *(member.path for member in retained)))
    paths = directories | {member.path for member in retained}
    return CompleteHarnessTree(
        initial.limits,
        stat.S_IMODE(namespace.root_stamp[2]),
        retained,
        tuple(sorted(directories)),
        tuple(row for row in namespace.modes if row[0] in paths),
    )


@dataclass(frozen=True, slots=True, init=False)
class SelectedHarnessSource:
    """Recheckable observation only; saved snapshots confer no source exclusion."""

    project_root: Path
    layout: object
    tree: CompleteHarnessTree
    namespace: object
    metadata_frames: tuple
    runtime_origin: object

    def __init__(
        self, key, project_root, layout, tree, namespace, frames, runtime_origin
    ):
        if key is not _KEY:
            raise TypeError("Selected harness source must be observed current")
        for name, value in {
            "project_root": project_root,
            "layout": layout,
            "tree": tree,
            "namespace": namespace,
            "metadata_frames": frames,
            "runtime_origin": runtime_origin,
        }.items():
            object.__setattr__(self, name, value)

    def __reduce__(self):
        raise TypeError("Selected harness source requires fresh current observation")

    @property
    def implementation_root(self):
        return self.layout.implementation_root

    @property
    def identity(self):
        return canonical_identity(
            {
                "schema": "literate-ai/selected-harness-source-observation@2",
                "project_root": str(self.project_root),
                "layout_identity": self.layout.layout_identity,
                "namespace_identity": self.namespace.identity,
                "tree_identity": self.tree.identity,
                "metadata_frames": self.metadata_frames,
                "runtime_origin_identity": self.runtime_origin.identity
                if self.runtime_origin is not None
                else None,
            }
        ).uri

    def require_current(self):
        current = capture_selected_harness_source(
            self.project_root, runtime_origin=self.runtime_origin
        )
        if (
            current.layout != self.layout
            or current.namespace.identity != self.namespace.identity
            or current.tree != self.tree
            or current.metadata_frames != self.metadata_frames
        ):
            raise ValueError(
                "Selected harness source changed during evidence preparation"
            )


def capture_selected_harness_source(project_root, *, runtime_origin=None):
    """Capture all current source at selected coordinates, before execution."""
    root = _root(Path(project_root))
    with _directory_access(root) as access:
        if access is None:
            raise ValueError(
                "Selected source capture requires native descriptor access"
            )
        documents, frames = _metadata(access)
        snapshot_raw = documents[INITIAL_RETAINED_SOURCE_PATH]
        snapshot = json.loads(snapshot_raw)
        if canonical_json_bytes(snapshot) + b"\n" != snapshot_raw:
            raise ValueError("Initial retained source snapshot is not canonical")
        initial = _initial_tree(snapshot)
        baseline = ProjectInitializationBaseline.from_dict(
            json.loads(documents[INITIALIZATION_BASELINE_FILE])
        )
        matches = [
            record
            for record in baseline.files
            if record.path
            in {INITIAL_RETAINED_SOURCE_PATH, f"litai/{INITIAL_RETAINED_SOURCE_PATH}"}
        ]
        if len(matches) != 1 or (
            matches[0].size != len(snapshot_raw)
            or matches[0].identity.digest != hashlib.sha256(snapshot_raw).hexdigest()
        ):
            raise ValueError(
                "Initial retained source snapshot differs from initialization baseline"
            )
        layout = resolve_structural_layout(
            root, json.loads(documents[_LIFT_SHIFT_PATH])
        )
        if layout.layout_identity is None:
            raise ValueError("Selected harness source requires a declared layout")
        limits = initial.limits
        if layout.implementation_directory == ".":
            from .retained_runtime_origin import compose_runtime_origin

            runtime_origin = compose_runtime_origin(root, runtime_origin)
            primary = project_lifecycle_lock_path(root)
            if runtime_origin is None and any(
                os.path.lexists(path)
                for path in (primary, Path(str(primary) + ".owner.json"))
            ):
                raise ValueError(
                    "Root source capture requires current runtime provenance"
                )
            # The observer sees both partitions; source bounds remain unchanged
            # after projecting out finite authored/runtime metadata.
            runtime_paths = (
                runtime_origin.current_paths(root) if runtime_origin is not None else ()
            )
            runtime_entries = set(runtime_paths)
            for name in runtime_paths:
                runtime_entries.update(
                    str(parent) for parent in Path(name).parents if str(parent) != "."
                )
            limits = RetainedProjectLimits(
                limits.max_entries
                + _PAYLOAD_LIMITS.max_entries
                + len(runtime_entries)
                + 4,
                max(limits.max_file_bytes, _PAYLOAD_LIMITS.max_file_bytes),
                limits.max_total_bytes
                + _PAYLOAD_LIMITS.max_total_bytes
                + max(1, len(runtime_paths)) * 65536,
            )
        namespace = observe_retained_layout_namespace(
            root, layout, limits, runtime_origin=runtime_origin
        )
        tree = _retained_tree(namespace, initial)
        if _metadata(access)[1] != frames:
            raise ValueError("Selected source authority changed during observation")
        access.require_current()
    return SelectedHarnessSource(
        _KEY, root, layout, tree, namespace, frames, runtime_origin
    )
