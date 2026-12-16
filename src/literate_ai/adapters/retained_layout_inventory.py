"""Read-only, complete POSIX namespace observations for retained-layout planning.

This is an unfinished transition primitive, not execution or movement authority.
Legacy retained source scopes keep their existing wire format and pruning rules.
"""

from __future__ import annotations

import hashlib
import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from literate_ai._lazy import load_symbol
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectManifest,
    RetainedProjectMember,
    RetainedProjectTreePolicy,
)

from .repository_orchestration import _worktree
from .retained_layout import (
    LEGACY_WRAPPER_COMPONENT,
    ResolvedRetainedLayout,
    RetainedLayoutError,
    RetainedLayoutSelection,
)
from .retained_project_inputs import (
    _directory_access,
    _HardlinkObservation,
    _inventory,
    _link_bytes,
    _root,
    _stamp,
    _stream,
)

if TYPE_CHECKING:
    from .lifecycle_lock import _LifecycleRuntimeCustody


_ORIGINAL_NAMESPACE_SCOPE = canonical_identity(
    {"kind": "retained-original-namespace", "version": 1}
).uri


@dataclass(frozen=True, slots=True)
class RetainedLayoutNamespace:
    """Exact observation, including modes and physical stamps outside the manifest.

    The manifest validates the complete alias graph across both file partitions.
    Its normalized execution modes do not replace the exact relocation modes.
    Shared ancestor directories are deliberately not assigned to either owner.
    """

    manifest: RetainedProjectManifest | None
    modes: tuple[tuple[str, int], ...]
    stamps: tuple[tuple[str, tuple[int, ...]], ...]
    root_stamp: tuple[int, ...]
    layout_identity: str
    limits: RetainedProjectLimits
    empty_roots: tuple[str, ...] = ()
    empty_directories: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.limits, RetainedProjectLimits):
            raise TypeError("Typed retained namespace bounds required")
        if self.manifest is not None and self.manifest.limits != self.limits:
            raise ValueError("Namespace and manifest bounds disagree")
        if self.manifest is not None and (self.empty_roots or self.empty_directories):
            raise ValueError(
                "Nonempty namespace cannot carry an empty-tree alternative"
            )

    @property
    def members(self) -> tuple[RetainedProjectMember, ...]:
        return () if self.manifest is None else self.manifest.members

    @property
    def roots(self) -> tuple[str, ...]:
        return self.empty_roots if self.manifest is None else self.manifest.roots

    @property
    def directories(self) -> tuple[str, ...]:
        return (
            self.empty_directories
            if self.manifest is None
            else self.manifest.directories
        )

    @property
    def identity(self) -> str:
        # Internal observation identity; this is neither an execution receipt nor
        # an extension to the legacy retained-project manifest wire format.
        return canonical_identity(
            {
                "kind": "retained-layout-namespace-observation",
                "layout_identity": self.layout_identity,
                "limits": self.limits.to_dict(),
                "root_stamp": self.root_stamp,
                "manifest": None if self.manifest is None else self.manifest.to_dict(),
                "empty_roots": self.empty_roots,
                "empty_directories": self.empty_directories,
                "modes": self.modes,
                "stamps": self.stamps,
            }
        ).uri

    @property
    def content_identity(self) -> str:
        """Stable bytes/topology/modes, separate from current physical custody.

        This includes every observed file and directory, including framework
        members. It does not mask runtime paths or qualify a public source plan.
        The full observation identity remains required for physical revalidation.
        """

        return canonical_identity(
            {
                "kind": "retained-layout-namespace-content",
                "layout_identity": self.layout_identity,
                "limits": self.limits.to_dict(),
                "root_mode": stat.S_IMODE(self.root_stamp[2]),
                "manifest": None if self.manifest is None else self.manifest.to_dict(),
                "empty_roots": self.empty_roots,
                "empty_directories": self.empty_directories,
                "modes": self.modes,
            }
        ).uri


@dataclass(frozen=True, slots=True)
class RetainedOriginalNamespace:
    """Pre-reservation observation; still not a published provenance record.

    The eventual initialization transaction must bind this exact observation
    before creating authority. Current descendant roles cannot reconstruct an
    original empty directory once framework files have been placed inside it.
    """

    namespace: RetainedLayoutNamespace

    @property
    def directory_geometry(self) -> tuple[tuple[str, int], ...]:
        modes = dict(self.namespace.modes)
        return (
            (".", stat.S_IMODE(self.namespace.root_stamp[2])),
            *((name, modes[name]) for name in self.namespace.directories),
        )


@dataclass(frozen=True, slots=True)
class RetainedOriginalRuntimeObservation:
    """A revalidated original tree plus current runtime custody observations.

    Saved values grant neither runtime exclusion nor mutation authority. The
    transition owner must retain and revalidate the actual live lock context.
    """

    source_content_identity: str
    physical_observation_identity: str
    original_directory_geometry: tuple[tuple[str, int], ...]
    runtime_paths: tuple[str, ...]


def observe_original_namespace_under_lifecycle_lock(
    project_root: Path,
    original: RetainedOriginalNamespace,
    custody: _LifecycleRuntimeCustody,
) -> RetainedOriginalRuntimeObservation:
    """Revalidate source across the exact canonical lock's own additions.

    No caller-supplied paths, directory allowlist or saved success flag is
    accepted. Original files at runtime coordinates refuse; original shared and
    empty directories remain original, even when a runtime file now uses them.
    This pre-mutation foundation does not move or omit any source node.
    """

    _LifecycleRuntimeCustody = load_symbol(
        "literate_ai.adapters.lifecycle_lock", "_LifecycleRuntimeCustody"
    )

    if (
        type(original) is not RetainedOriginalNamespace
        or type(custody) is not _LifecycleRuntimeCustody
    ):
        raise TypeError("Typed original namespace and live lifecycle custody required")
    before = original.namespace
    if before.layout_identity != _ORIGINAL_NAMESPACE_SCOPE or any(
        member.role != "retained" for member in before.members
    ):
        raise RetainedLayoutError(
            "Original namespace does not describe original inputs"
        )
    root = _root(Path(project_root))
    runtime = custody.snapshot(root)
    runtime_paths = {item.relative_path for item in runtime}
    original_files = {member.path: member for member in before.members}
    if runtime_paths.intersection((*original_files, *before.directories)):
        raise RetainedLayoutError("Original input collides with a runtime reservation")
    custody.require_initial_source_provenance(root, before.identity)
    runtime_parents = set()
    for relative in runtime_paths:
        parent = relative.rpartition("/")[0]
        while parent:
            runtime_parents.add(parent)
            parent = parent.rpartition("/")[0]
    # Account for exactly two canonical files and their two possible parents.
    # Source budgets are unchanged; runtime uses the exact live file sizes.
    if len(runtime_paths) != 2 or len(runtime_parents) != 2:
        raise RetainedLayoutError("Canonical runtime reservation shape changed")
    limits = RetainedProjectLimits(
        before.limits.max_entries + 4,
        max(before.limits.max_file_bytes, *(item.stamp[3] for item in runtime)),
        before.limits.max_total_bytes + sum(item.stamp[3] for item in runtime),
    )
    current = _observe_namespace(
        root,
        frozenset(),
        _ORIGINAL_NAMESPACE_SCOPE,
        limits,
        preserve_project_git_administration=True,
    )
    if custody.snapshot(root) != runtime:
        raise RetainedLayoutError("Live runtime custody changed during observation")
    current_files = {member.path: member for member in current.members}
    if (
        set(current_files) != set(original_files) | runtime_paths
        or set(current.directories) != set(before.directories) | runtime_parents
    ):
        raise RetainedLayoutError("Original namespace membership changed")
    if current.root_stamp[:3] != before.root_stamp[:3]:
        raise RetainedLayoutError("Original root custody changed")
    old_stamps = dict(before.stamps)
    new_stamps = dict(current.stamps)
    for path, member in original_files.items():
        if current_files[path] != member or new_stamps[path] != old_stamps[path]:
            raise RetainedLayoutError("Original file changed after planning")
    for path in before.directories:
        old, new = old_stamps[path], new_stamps[path]
        unchanged = old[:3] == new[:3] if path in runtime_parents else old == new
        if not unchanged:
            raise RetainedLayoutError("Original directory changed after planning")
    for item in runtime:
        if new_stamps[item.relative_path] != item.stamp:
            raise RetainedLayoutError("Observed runtime file differs from live custody")
    return RetainedOriginalRuntimeObservation(
        source_content_identity=before.content_identity,
        physical_observation_identity=current.identity,
        original_directory_geometry=original.directory_geometry,
        runtime_paths=tuple(sorted(runtime_paths)),
    )


def observe_original_retained_namespace(
    project_root: Path,
    limits: RetainedProjectLimits,
) -> RetainedOriginalNamespace:
    """Observe original inputs before any framework reservation is made.

    Existing conventional metadata and ignored directories are all retained.
    Only the enclosing repository's validated Git administration stays outside
    the source partition. This read-only primitive creates no layout declaration.
    """

    root = _root(Path(project_root))
    namespace = _observe_namespace(
        root,
        frozenset(),
        _ORIGINAL_NAMESPACE_SCOPE,
        limits,
        preserve_project_git_administration=True,
    )
    return RetainedOriginalNamespace(namespace)


def observe_retained_root_namespace(
    project_root: Path,
    layout: ResolvedRetainedLayout,
    limits: RetainedProjectLimits,
    *,
    runtime_origin=None,
) -> RetainedLayoutNamespace:
    """Observe every current input, including ignored files and future additions.

    Only a validated repository's direct Git administration is left in place.
    No caller-supplied directory exclusions or source allowlist are accepted.
    This POSIX foundation cannot yet qualify Windows or a relocation transaction.
    """

    root = _root(Path(project_root))
    if (
        layout.implementation_directory != "."
        or layout.implementation_root != root
        or layout.layout_identity is None
    ):
        raise RetainedLayoutError(
            "An explicit structurally resolved root layout is required"
        )
    selection = RetainedLayoutSelection.from_values(layout.wrapper_component, ".")
    if layout.wrapper_root != root.joinpath(*selection.wrapper_component.split("/")):
        raise RetainedLayoutError("Resolved wrapper coordinates disagree")
    runtime_paths = frozenset()
    if runtime_origin is not None:
        InitialRuntimeOrigin = load_symbol(
            "literate_ai.adapters.retained_layout_runtime_origin",
            "InitialRuntimeOrigin",
        )
        RetainedRuntimeOrigin = load_symbol(
            "literate_ai.adapters.retained_runtime_origin", "RetainedRuntimeOrigin"
        )

        if type(runtime_origin) not in (InitialRuntimeOrigin, RetainedRuntimeOrigin):
            raise TypeError("Typed runtime provenance required")
        runtime_paths = runtime_origin.current_paths(root)
    observed = _observe_namespace(
        root,
        layout.framework_owned_paths | runtime_paths,
        layout.layout_identity,
        limits,
        preserve_project_git_administration=True,
    )
    if (
        runtime_origin is not None
        and runtime_origin.current_paths(root) != runtime_paths
    ):
        raise RetainedLayoutError(
            "Runtime provenance changed during namespace observation"
        )
    return observed


def observe_retained_layout_namespace(
    project_root: Path,
    layout: ResolvedRetainedLayout,
    limits: RetainedProjectLimits,
    *,
    runtime_origin=None,
) -> RetainedLayoutNamespace:
    """Observe the current implementation without granting transition authority.

    Directory placement captures the entire implementation, including ignored
    files and independent child metadata. Only repository-root placement leaves
    the validated enclosing project's Git administration outside the partition.
    Empty implementations retain actual directories/modes without inventing a
    manifest member or changing the legacy nonempty-manifest contract.
    """

    if layout.implementation_directory == ".":
        return observe_retained_root_namespace(
            project_root, layout, limits, runtime_origin=runtime_origin
        )
    if runtime_origin is not None:
        raise RetainedLayoutError("Runtime provenance applies only to a root namespace")
    project = _root(Path(project_root))
    selection = RetainedLayoutSelection.from_values(
        layout.wrapper_component, layout.implementation_directory
    )
    expected = project.joinpath(*selection.implementation_directory.split("/"))
    expected_wrapper = project.joinpath(*selection.wrapper_component.split("/"))
    if (
        layout.implementation_root != expected
        or layout.wrapper_root != expected_wrapper
        or layout.framework_owned_paths
    ):
        raise RetainedLayoutError("Resolved implementation coordinates disagree")
    if layout.layout_identity is None and (
        layout.wrapper_component != LEGACY_WRAPPER_COMPONENT
        or layout.implementation_directory
        != f"{LEGACY_WRAPPER_COMPONENT}/implementation"
    ):
        raise RetainedLayoutError("Nonlegacy layout requires a declaration identity")
    source = _root(expected)
    identity = (
        layout.layout_identity
        or canonical_identity(
            {
                "legacy_layout": {
                    "wrapper_component": layout.wrapper_component,
                    "implementation_directory": layout.implementation_directory,
                },
            }
        ).uri
    )
    return _observe_namespace(
        source,
        frozenset(),
        identity,
        limits,
        preserve_project_git_administration=False,
    )


def _observe_namespace(
    root: Path,
    owned: frozenset[str],
    layout_identity: str,
    limits: RetainedProjectLimits,
    *,
    preserve_project_git_administration: bool,
) -> RetainedLayoutNamespace:
    if os.name == "nt":
        raise RetainedLayoutError(
            "Retained topology observation requires a POSIX worker"
        )
    if not isinstance(limits, RetainedProjectLimits):
        raise TypeError("Typed retained namespace bounds required")
    ContentIdentity.parse_uri(layout_identity)
    root_before = _stamp(root.lstat())
    device = root_before[0]
    with _directory_access(root) as access:

        def roots() -> tuple[str, ...]:
            descriptor = access.directory(())[0] if access is not None else root
            names = []
            with os.scandir(descriptor) as entries:
                for entry in entries:
                    names.append(entry.name)
                    if len(names) > limits.max_entries:
                        raise RetainedLayoutError("Root namespace exceeds entry bound")
            return tuple(sorted(names))

        initial_roots = roots()
        git_stamp = None
        if ".git" in initial_roots and preserve_project_git_administration:
            if any(n != ".git" and n.casefold() == ".git" for n in initial_roots):
                raise RetainedLayoutError("Retained path aliases Git administration")
            _worktree(root)
            git_stat = (
                access.metadata(root / ".git") if access else (root / ".git").lstat()
            )
            if stat.S_ISREG(git_stat.st_mode) and git_stat.st_nlink != 1:
                raise RetainedLayoutError(
                    "Git administration marker is multiply linked"
                )
            git_stamp = _stamp(git_stat)
        selected_roots = tuple(
            n for n in initial_roots if n != ".git" or git_stamp is None
        )
        opening = {}
        topology = _HardlinkObservation()

        def observe(name, metadata):
            if metadata.st_dev != device:
                raise RetainedLayoutError(
                    "Root namespace crosses a filesystem boundary"
                )
            opening[name] = (*_stamp(metadata), metadata.st_nlink)
            topology.observe(name, metadata)

        names, directories = _inventory(
            root,
            selected_roots,
            limits.max_entries,
            allow_internal_symlinks=True,
            access=access,
            observe=observe,
        )
        aliases, _ = topology.finish()
        if not owned.issubset(names):
            raise RetainedLayoutError(
                "Framework partition omits a current regular file"
            )
        # Original inputs may retain case-sensitive spellings. An alias of a
        # framework file or its physical ancestor cannot form a second owner.
        framework_spelling = {}
        for name in owned:
            parts = name.split("/")
            for i in range(1, len(parts) + 1):
                prefix = "/".join(parts[:i])
                framework_spelling[unicodedata.normalize("NFC", prefix.casefold())] = (
                    prefix
                )
        for name in (*names, *directories):
            parts = name.split("/")
            for i in range(1, len(parts) + 1):
                prefix = "/".join(parts[:i])
                expected = framework_spelling.get(
                    unicodedata.normalize("NFC", prefix.casefold())
                )
                if expected is not None and expected != prefix:
                    raise RetainedLayoutError(
                        "Retained path aliases framework authority"
                    )
        members = []
        total = 0
        for name in names:
            metadata = opening[name]
            if name in owned and not stat.S_ISREG(metadata[2]):
                raise RetainedLayoutError(
                    "Framework partition requires direct regular files"
                )
            size, mode, digest = _stream(
                root, name, limits.max_file_bytes, access=access
            )
            total += size
            if total > limits.max_total_bytes:
                raise RetainedLayoutError("Root namespace exceeds total byte bound")
            target = None
            if stat.S_ISLNK(metadata[2]):
                target = _link_bytes(root, name, limits.max_file_bytes, access).decode(
                    "utf-8"
                )
                # The second read must describe the bytes whose digest was sealed.
                if hashlib.sha256(target.encode("utf-8")).hexdigest() != digest:
                    raise RetainedLayoutError(
                        "Retained alias changed during observation"
                    )
            members.append(
                RetainedProjectMember(
                    path=name,
                    size=size,
                    mode=mode,
                    sha256=digest,
                    role="framework" if name in owned else "retained",
                    symlink_target=target,
                    hardlink_target=aliases.get(name),
                )
            )
        manifest = (
            RetainedProjectManifest(
                roots=selected_roots,
                members=tuple(members),
                limits=limits,
                directories=directories,
                tree_policy=RetainedProjectTreePolicy(case_sensitive=True),
            )
            if members
            else None
        )
        by_path = {m.path: m for m in members}
        directory_roles: dict[str, set[str]] = {}
        for member in members:
            parent = member.path.rpartition("/")[0]
            while parent:
                directory_roles.setdefault(parent, set()).add(member.role)
                parent = parent.rpartition("/")[0]
        for member in members:
            if member.hardlink_target is not None:
                if member.role != by_path[member.hardlink_target].role:
                    raise RetainedLayoutError(
                        "Hardlink crosses the ownership partition"
                    )
            target = member.symlink_destination
            if target is None:
                continue
            # A directory alias includes all its descendants, including framework
            # files below an ancestor shared with retained inputs.
            target_roles = (
                {by_path[target].role}
                if target in by_path
                else directory_roles.get(target, set())
            )
            if target_roles and target_roles != {member.role}:
                raise RetainedLayoutError("Symlink crosses the ownership partition")
        closing = {}
        final_names, final_directories = _inventory(
            root,
            selected_roots,
            limits.max_entries,
            allow_internal_symlinks=True,
            access=access,
            observe=lambda n, s: closing.__setitem__(n, (*_stamp(s), s.st_nlink)),
        )
        if (final_names, final_directories, closing, roots()) != (
            names,
            directories,
            opening,
            initial_roots,
        ):
            raise RetainedLayoutError("Root namespace changed during observation")
        for member in members:
            size, mode, digest = _stream(
                root, member.path, limits.max_file_bytes, access=access
            )
            if (size, mode, digest) != (member.size, member.mode, member.sha256):
                raise RetainedLayoutError("Root bytes changed during observation")
        if git_stamp is not None:
            _worktree(root)
            current_git = (
                access.metadata(root / ".git") if access else (root / ".git").lstat()
            )
            if _stamp(current_git) != git_stamp:
                raise RetainedLayoutError(
                    "Git administration changed during observation"
                )
        if _stamp(root.lstat()) != root_before:
            raise RetainedLayoutError("Root directory changed during observation")
    return RetainedLayoutNamespace(
        manifest=manifest,
        modes=tuple((n, stat.S_IMODE(s[2])) for n, s in sorted(opening.items())),
        stamps=tuple(sorted(opening.items())),
        root_stamp=root_before,
        layout_identity=layout_identity,
        limits=limits,
        empty_roots=selected_roots if manifest is None else (),
        empty_directories=directories if manifest is None else (),
    )
