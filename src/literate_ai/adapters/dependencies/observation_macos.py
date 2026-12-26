"""macOS Mach-O closure observation and dyld_info output parsers."""

from __future__ import annotations

import json
import posixpath
import re
import subprocess
import sys
from collections import deque
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from literate_ai.adapters.macos_loader_paths import MacOsLoaderPaths
from literate_ai.contracts import canonical_identity

from .observation_common import (
    _MAX_TOOL_OUTPUT,
    _artifact_root,
    _explicit_artifact_files,
    _explicit_library_roots,
    _facade_attr,
    _file_component,
    _file_component_ref,
    _file_digest,
    _is_macho,
    _native_artifact_files,
    _native_dependency_edges,
    _normalized_observation,
    _ordered_unique,
    _resolve_command,
    _resolve_non_symlink_tool,
    _symlink_chain_snapshot,
)
from .observation_facts import (
    _INSPECTION_FACTS,
    _INSPECTION_WORKERS,
    _MachOMaterializedFile,
    _macos_boot_session,
    _remember_inspection_fact,
    _save_persistent_dependency_facts,
)
from .observation_npm_launcher import (
    _npm_launcher_dependencies,
    _npm_toolchain_launcher_dependencies,
)
from .types import DependencyObservationError, HostDependencyObservation

_UUID = re.compile(r"^[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}$")


@dataclass(frozen=True, slots=True)
class _MachOImage:
    path: str
    uuids: tuple[tuple[str, str], ...]
    linked_paths: tuple[tuple[str, bool], ...]
    rpaths: tuple[str, ...]
    materialized_file: _MachOMaterializedFile | None = None


class MacOsMachODependencyObserver:
    """Observe the exact recursive Mach-O and npm closure used on macOS."""

    def __init__(
        self,
        *,
        toolchain_commands: Sequence[Sequence[str]] = (),
        lifecycle_commands: Sequence[str] = (),
        xcrun_command: Sequence[str] = ("xcrun",),
        library_roots: Sequence[Path] = (),
        artifact_files: Sequence[Path] | None = None,
        loader_paths: MacOsLoaderPaths | None = None,
        toolchain_runtime_paths: bool = False,
        inspection_environment: Mapping[str, str] | None = None,
    ) -> None:
        self.toolchain_commands = tuple(tuple(item) for item in toolchain_commands)
        self.lifecycle_commands = tuple(lifecycle_commands)
        self.xcrun_command = tuple(xcrun_command)
        self._bound_inspection_environment = (
            dict(inspection_environment) if inspection_environment is not None else None
        )
        self.library_roots = _explicit_library_roots(library_roots)
        self.artifact_files = _explicit_artifact_files(artifact_files)
        if loader_paths is not None and not isinstance(loader_paths, MacOsLoaderPaths):
            raise ValueError("macOS loader paths must be a typed projection")
        self.loader_paths = loader_paths
        if type(toolchain_runtime_paths) is not bool or (
            toolchain_runtime_paths and loader_paths is None
        ):
            raise ValueError(
                "Toolchain runtime paths require explicit loader authority"
            )
        self.toolchain_runtime_paths = toolchain_runtime_paths
        self._inspector_paths = ()
        if not self.xcrun_command:
            raise ValueError("xcrun command cannot be empty")

    def observe(
        self, build: Mapping[str, object], *, root_ref: str
    ) -> HostDependencyObservation:
        if sys.platform != "darwin":
            raise DependencyObservationError(
                "dependencies.macos-host-required",
                "Mach-O dependency observation requires a macOS host",
            )
        if self._bound_inspection_environment is None:
            xcrun = _resolve_non_symlink_tool(self.xcrun_command[0])
            lookup = ("--find", "dyld_info")
        else:
            xcrun = _resolve_non_symlink_tool("/usr/bin/xcrun")
            lookup = ("--no-cache", "--sdk", "macosx", "--find", "dyld_info")
        xcrun_digest = _file_digest(xcrun)
        dyld_output = self._run_tool(xcrun, lookup)
        dyld_info = Path(dyld_output.strip())
        if self._bound_inspection_environment is not None and dyld_info.is_absolute():
            try:
                dyld_info = dyld_info.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise DependencyObservationError(
                    "dependencies.macos-inspector-unsafe",
                    "xcrun selected an unavailable dyld_info executable",
                ) from exc
        if (
            not dyld_info.is_absolute()
            or dyld_info.is_symlink()
            or not dyld_info.is_file()
        ):
            raise DependencyObservationError(
                "dependencies.macos-inspector-unsafe",
                "xcrun selected an unsafe dyld_info executable",
            )
        dyld_digest = _file_digest(dyld_info)
        self._dyld_info = dyld_info
        self._inspector_paths = tuple(str(p.resolve()) for p in (xcrun, dyld_info))
        self._dyld_digest = (
            dyld_digest
            if self._bound_inspection_environment is None
            else canonical_identity(
                {
                    "digest": dyld_digest,
                    "environment": self._bound_inspection_environment,
                }
            ).uri
        )
        self._validated_paths: dict[str, bool] = {}
        artifact_root = _artifact_root(build)
        seed_paths: dict[str, set[str]] = {}
        direct_seed_paths: set[str] = set()
        for inspector in (xcrun, dyld_info):
            if not _is_macho(inspector):
                raise DependencyObservationError(
                    "dependencies.macos-inspector-format-invalid",
                    f"dependency inspector {inspector} is not a Mach-O executable",
                )
            inspector_path = str(inspector.resolve())
            seed_paths.setdefault(inspector_path, set()).update({"build", "toolchain"})
            direct_seed_paths.add(inspector_path)
        for path in _native_artifact_files(
            artifact_root, self.artifact_files, _is_macho
        ):
            artifact_path = str(path.resolve())
            seed_paths.setdefault(artifact_path, set()).update({"runtime", "system"})
            direct_seed_paths.add(artifact_path)
        npm_components: list[dict[str, object]] = [
            _file_component(
                xcrun,
                _file_component_ref(xcrun, prefix="host-inspector"),
                name="xcrun",
                scopes=("build", "toolchain"),
            ),
            _file_component(
                dyld_info,
                _file_component_ref(dyld_info, prefix="host-inspector"),
                name="dyld_info",
                scopes=("build", "toolchain"),
            ),
        ]
        npm_edges: list[tuple[str, str]] = [
            (root_ref, _file_component_ref(xcrun, prefix="host-inspector")),
            (root_ref, _file_component_ref(dyld_info, prefix="host-inspector")),
        ]
        npm_native_owners: dict[str, str] = {}
        launcher_runtime_edges: list[tuple[str, str]] = []
        for command in self.toolchain_commands:
            executable = _resolve_command(command)
            if not _is_macho(executable):
                observed = _npm_toolchain_launcher_dependencies(
                    executable,
                    command[0],
                    root_ref=root_ref,
                    native_predicate=_is_macho,
                )
                if observed is None:
                    raise DependencyObservationError(
                        "dependencies.macos-toolchain-not-macho",
                        f"toolchain command {executable} is not a direct Mach-O binary",
                    )
                package_observation, native_owners, runtime_edges = observed
                npm_components.extend(package_observation.components)
                npm_edges.extend(package_observation.edges)
                npm_native_owners.update(native_owners)
                launcher_runtime_edges.extend(runtime_edges)
                for native in (*native_owners, *(edge[1] for edge in runtime_edges)):
                    seed_paths.setdefault(native, set()).update({"build", "toolchain"})
                continue
            executable_path = str(executable)
            seed_paths.setdefault(executable_path, set()).update({"build", "toolchain"})
            direct_seed_paths.add(executable_path)
        for command in self.lifecycle_commands:
            launcher = _resolve_command((command,))
            if _is_macho(launcher):
                launcher_ref = _file_component_ref(
                    launcher, prefix="lifecycle-launcher"
                )
                npm_components.append(
                    _file_component(
                        launcher,
                        launcher_ref,
                        name=f"{command}-launcher",
                        scopes=("build", "toolchain"),
                    )
                )
                npm_edges.append((root_ref, launcher_ref))
                seed_paths.setdefault(str(launcher), set()).update(
                    {"build", "toolchain"}
                )
                direct_seed_paths.add(str(launcher))
                continue
            package_observation, native_owners, runtime_edges = (
                _npm_launcher_dependencies(
                    launcher,
                    command,
                    root_ref=root_ref,
                    prefix="lifecycle-launcher",
                    native_predicate=_is_macho,
                )
            )
            npm_components.extend(package_observation.components)
            npm_edges.extend(package_observation.edges)
            npm_native_owners.update(native_owners)
            launcher_runtime_edges.extend(runtime_edges)
            for native in (*native_owners, *(edge[1] for edge in runtime_edges)):
                seed_paths.setdefault(native, set()).update({"build", "toolchain"})

        if not seed_paths:
            raise DependencyObservationError(
                "dependencies.macos-seed-missing",
                "no generated, runtime, compiler, or lifecycle Mach-O binary "
                "was observed",
            )
        images, image_edges = self._closure(seed_paths)
        if (
            _file_digest(xcrun) != xcrun_digest
            or _file_digest(dyld_info) != dyld_digest
        ):
            raise DependencyObservationError(
                "dependencies.macos-inspector-changed",
                "xcrun or dyld_info changed during dependency observation",
            )
        components = [*npm_components]
        refs: dict[str, str] = {}
        for image in images:
            ref = _macho_ref(image)
            refs[image.path] = ref
            scopes = tuple(sorted(seed_paths.get(image.path, {"system"})))
            components.append(_macho_component(image, ref, scopes=scopes))
        edges = [*npm_edges]
        for inspector in (xcrun, dyld_info):
            edges.append(
                (
                    _file_component_ref(inspector, prefix="host-inspector"),
                    refs[str(inspector.resolve())],
                )
            )
        edges.extend(
            _native_dependency_edges(
                root_ref,
                refs=refs,
                direct_seed_paths=direct_seed_paths,
                image_edges=image_edges,
                native_owners=npm_native_owners,
                launcher_runtime_edges=launcher_runtime_edges,
            )
        )
        _save_persistent_dependency_facts()
        return _normalized_observation(components, edges)

    def _closure(
        self, seed_paths: Mapping[str, set[str]]
    ) -> tuple[tuple[_MachOImage, ...], tuple[tuple[str, str], ...]]:
        images: dict[str, _MachOImage] = {}
        edges: set[tuple[str, str]] = set()
        executable_roots = {
            path: str(Path(path).parent) for path in seed_paths if Path(path).exists()
        }
        loader_paths = getattr(self, "loader_paths", None)
        pending: deque[tuple[str, str, tuple[str, ...], bool]] = deque()
        for path in sorted(executable_roots):
            selected_tool = (
                getattr(self, "toolchain_runtime_paths", False)
                and path not in getattr(self, "_inspector_paths", ())
                and "build" in seed_paths[path]
            )
            runtime = loader_paths is not None and (
                "runtime" in seed_paths[path] or selected_tool
            )
            pending.append((path, executable_roots[path], (), runtime))
            if runtime and "build" in seed_paths[path] and not selected_tool:
                pending.append((path, executable_roots[path], (), False))
        processed: set[tuple[str, str, tuple[str, ...], bool]] = set()

        def links(state):
            path, executable_dir, inherited_rpaths, runtime = state
            loader_dir = str(Path(path).parent)
            rpaths = self._expanded_rpaths(
                images[path].rpaths,
                loader_dir=loader_dir,
                executable_dir=executable_dir,
                inherited_rpaths=inherited_rpaths,
            )
            targets = []
            for load_path, weak in images[path].linked_paths:
                target = self._resolve_load_path(
                    load_path,
                    loader_dir=loader_dir,
                    executable_dir=executable_dir,
                    rpaths=rpaths,
                    weak=weak,
                    loader_paths=loader_paths if runtime else None,
                )
                if target is not None:
                    targets.append((target, executable_dir, rpaths, runtime))
            return targets

        # Every inspection and link resolution in one breadth-first level is
        # independent, so each level runs concurrently. Results merge in queue
        # order, and the first failure in that order is the one raised.
        _macos_boot_session()
        workers = _facade_attr("_INSPECTION_WORKERS", _INSPECTION_WORKERS)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while pending:
                level = []
                while pending:
                    state = pending.popleft()
                    if state not in processed:
                        processed.add(state)
                        level.append(state)
                fresh = tuple(
                    dict.fromkeys(path for path, *_ in level if path not in images)
                )
                images.update(zip(fresh, pool.map(self._inspect, fresh), strict=True))
                for state, targets in zip(level, pool.map(links, level), strict=True):
                    for target in targets:
                        edges.add((state[0], target[0]))
                        pending.append(target)
        return tuple(images[path] for path in sorted(images)), tuple(sorted(edges))

    @staticmethod
    def _expanded_rpaths(
        raw_rpaths: Sequence[str],
        *,
        loader_dir: str,
        executable_dir: str,
        inherited_rpaths: Sequence[str],
    ) -> tuple[str, ...]:
        expanded: list[str] = []
        for raw in raw_rpaths:
            value = raw.replace("@loader_path", loader_dir).replace(
                "@executable_path", executable_dir
            )
            if value.startswith("@rpath/"):
                suffix = value.removeprefix("@rpath/")
                expanded.extend(
                    posixpath.normpath(posixpath.join(parent, suffix))
                    for parent in inherited_rpaths
                )
            elif value.startswith("/"):
                expanded.append(posixpath.normpath(value))
            else:
                raise DependencyObservationError(
                    "dependencies.macos-rpath-unsupported",
                    f"unsupported Mach-O LC_RPATH value {raw!r}",
                )
        return _ordered_unique((*expanded, *inherited_rpaths))

    def _inspect(self, path: str) -> _MachOImage:
        exact_path = Path(path)
        # Some Apple frameworks are valid dyld-shared-cache images whose public
        # filesystem path is an intentionally dangling compatibility symlink.  Only
        # paths which currently resolve to bytes are materialized; dyld UUID evidence
        # remains authoritative for shared-cache-only images.
        materialized = exact_path.exists()
        binding_before = _macho_materialized_file(exact_path) if materialized else None
        # Inspect each image once. The sectioned output supports all three facts;
        # starting a second inspector for load commands adds no authority.
        key = self._dyld_fact_key("inspect", path, binding_before)
        cached = _INSPECTION_FACTS.get(key) if key is not None else None
        if cached is None:
            summary = self._run_dyld(
                ("-uuid", "-linked_dylibs", "-load_commands", path)
            )
            uuids, linked = parse_dyld_info_links(summary)
            if not uuids:
                raise DependencyObservationError(
                    "dependencies.macos-uuid-missing",
                    f"dyld_info did not report an exact Mach-O UUID for {path}",
                )
            rpaths = parse_dyld_info_rpaths(summary)
        else:
            uuids, linked, rpaths = cached
        materialized_after = exact_path.exists()
        binding_after = (
            _macho_materialized_file(exact_path) if materialized_after else None
        )
        if materialized_after != materialized or binding_after != binding_before:
            raise DependencyObservationError(
                "dependencies.macos-image-changed",
                f"Mach-O image changed during inspection: {path}",
            )
        if key is not None and cached is None:
            _remember_inspection_fact(key, (uuids, linked, rpaths))
        return _MachOImage(path, uuids, linked, rpaths, binding_before)

    def _dyld_fact_key(
        self, kind: str, path: str, binding: _MachOMaterializedFile | None
    ) -> tuple[object, ...] | None:
        """Key one reusable dyld_info fact, or ``None`` when it must be re-observed."""

        # Fixture or subclass inspectors are never memoized with real inspector facts.
        if type(self)._run_dyld is not MacOsMachODependencyObserver._run_dyld:
            return None
        digest = getattr(self, "_dyld_digest", None)
        if not isinstance(digest, str):
            return None
        if binding is None:
            session = _macos_boot_session()
            if session is None:
                return None
            identity: tuple[object, ...] = ("shared-cache", session)
        else:
            identity = ("file", binding)
        return (kind, digest, path, identity)

    def _resolve_load_path(
        self,
        load_path: str,
        *,
        loader_dir: str,
        executable_dir: str,
        rpaths: Sequence[str],
        weak: bool = False,
        loader_paths: MacOsLoaderPaths | None = None,
    ) -> str | None:
        before, after = loader_paths.candidates(load_path) if loader_paths else ((), ())
        for candidate in before:
            if self._valid_load_candidate(candidate):
                return candidate
        candidates: list[str] = []
        if load_path.startswith("@loader_path/"):
            candidates.append(
                posixpath.normpath(posixpath.join(loader_dir, load_path[13:]))
            )
        elif load_path.startswith("@executable_path/"):
            candidates.append(
                posixpath.normpath(posixpath.join(executable_dir, load_path[17:]))
            )
        elif load_path.startswith("@rpath/"):
            suffix = load_path[7:]
            for raw in rpaths:
                expanded = raw.replace("@loader_path", loader_dir).replace(
                    "@executable_path", executable_dir
                )
                if expanded.startswith("@rpath"):
                    continue
                candidates.append(posixpath.normpath(posixpath.join(expanded, suffix)))
            candidates.extend(str(root / suffix) for root in self.library_roots)
        elif load_path.startswith("/"):
            candidates.append(posixpath.normpath(load_path))
        elif (
            "/" not in load_path
            and load_path
            and (self.library_roots or loader_paths is not None)
        ):
            candidates.extend(str(root / load_path) for root in self.library_roots)
        else:
            raise DependencyObservationError(
                "dependencies.macos-load-path-unsupported",
                f"unsupported Mach-O load path {load_path!r}",
            )
        valid: set[str] = set()
        for candidate in candidates:
            if self._valid_load_candidate(candidate):
                valid.add(candidate)
        if not valid:
            for candidate in after:
                if self._valid_load_candidate(candidate):
                    return candidate
        if not valid and weak:
            return None
        if len(valid) != 1:
            raise DependencyObservationError(
                "dependencies.macos-load-path-ambiguous",
                f"Mach-O load path {load_path!r} resolved to {len(valid)} images",
            )
        return next(iter(valid))

    def _valid_load_candidate(self, candidate):
        cache = getattr(self, "_validated_paths", None)
        accepted = cache.get(candidate) if isinstance(cache, dict) else None
        if accepted is None:
            key = self._validation_fact_key(candidate)
            accepted = _INSPECTION_FACTS.get(key) if key is not None else None
            if accepted is None:
                try:
                    self._run_dyld(("-validate_only", candidate))
                except DependencyObservationError:
                    accepted = False
                else:
                    accepted = True
                if key is not None and key == self._validation_fact_key(candidate):
                    _remember_inspection_fact(key, accepted)
            if isinstance(cache, dict):
                cache[candidate] = accepted
        return accepted

    def _validation_fact_key(self, candidate: str) -> tuple[object, ...] | None:
        if self._dyld_fact_key("validate", candidate, None) is None:
            return None
        path = Path(candidate)
        if not path.exists():
            return self._dyld_fact_key("validate", candidate, None)
        try:
            binding = _macho_materialized_file(path)
        except DependencyObservationError:
            return None
        return self._dyld_fact_key("validate", candidate, binding)

    def _run_dyld(self, arguments: Sequence[str]) -> str:
        dyld_info = getattr(self, "_dyld_info", None)
        if not isinstance(dyld_info, Path):
            raise DependencyObservationError(
                "dependencies.macos-inspector-unpinned",
                "dyld_info was not pinned before dependency observation",
            )
        return self._run_tool(dyld_info, arguments)

    def _run_tool(self, tool: Path, arguments: Sequence[str]) -> str:
        command = [str(tool), *arguments]
        tool_identity = _file_digest(tool)
        max_output = _facade_attr("_MAX_TOOL_OUTPUT", _MAX_TOOL_OUTPUT)
        try:
            completed = subprocess.run(
                command,
                env=self._bound_inspection_environment,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DependencyObservationError(
                "dependencies.macos-inspector-failed",
                "xcrun dyld_info could not inspect the complete Mach-O closure",
            ) from exc
        if _file_digest(tool) != tool_identity:
            raise DependencyObservationError(
                "dependencies.macos-inspector-changed",
                "dependency inspector changed while it was executing",
            )
        output = completed.stdout + completed.stderr
        if len(output) > max_output or completed.returncode != 0:
            raise DependencyObservationError(
                "dependencies.macos-inspector-failed",
                "xcrun dyld_info rejected a required Mach-O image",
            )
        try:
            return output.decode("utf-8")
        except UnicodeError as exc:
            raise DependencyObservationError(
                "dependencies.macos-inspector-output-invalid",
                "xcrun dyld_info emitted non-UTF-8 output",
            ) from exc


def parse_dyld_info_summary(
    text: str,
) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...]]:
    uuids, links = parse_dyld_info_links(text)
    return uuids, tuple(path for path, _weak in links)


def parse_dyld_info_links(
    text: str,
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, bool], ...]]:
    """Parse exact Mach-O UUIDs and preserve weak-link load attributes."""

    arch: str | None = None
    section: str | None = None
    uuids: set[tuple[str, str]] = set()
    linked: dict[str, bool] = {}
    for raw in text.splitlines():
        stripped = raw.strip()
        header = re.search(r"\[([^]]+)\]:$", stripped)
        if header:
            arch = header.group(1)
            section = None
            continue
        if stripped.startswith("-") and stripped.endswith(":"):
            section = {
                "-uuid:": "uuid",
                "-linked_dylibs:": "linked",
            }.get(stripped)
            continue
        if section == "uuid" and arch is not None and _UUID.fullmatch(stripped):
            uuids.add((arch, stripped.lower()))
        elif section == "linked":
            match = re.fullmatch(r"(.*?)([/@].*)", stripped)
            if match:
                attributes, path = match.groups()
                weak = "weak-link" in attributes.split()
                normalized_path = path.strip()
                if normalized_path:
                    linked[normalized_path] = linked.get(normalized_path, True) and weak
    return tuple(sorted(uuids)), tuple(sorted(linked.items()))


def parse_dyld_info_rpaths(text: str) -> tuple[str, ...]:
    result: set[str] = set()
    lines = iter(text.splitlines())
    for raw in lines:
        if raw.strip() != "cmd: LC_RPATH":
            continue
        for following in lines:
            stripped = following.strip()
            if stripped.startswith(("path:", "rpath:")):
                _label, value = stripped.split(":", 1)
                value = value.strip().strip('"')
                if value:
                    result.add(value)
                break
            if stripped.startswith("Load command #"):
                break
    return tuple(sorted(result))


def _macho_component(
    image: _MachOImage, ref: str, *, scopes: Sequence[str]
) -> dict[str, object]:
    properties = [
        {"name": "literate-ai:dependency-kind", "value": "system"},
        *(
            {"name": "literate-ai:dependency-scope", "value": scope}
            for scope in sorted(set(scopes) | {"system"})
        ),
        {"name": "literate-ai:macho-path", "value": image.path},
        *(
            {"name": f"literate-ai:macho-uuid:{arch}", "value": uuid}
            for arch, uuid in image.uuids
        ),
    ]
    materialized = image.materialized_file
    if materialized is not None:
        properties.append(
            {
                "name": "literate-ai:macho-resolved-path",
                "value": materialized.resolved_path,
            }
        )
        properties.extend(
            {
                "name": "literate-ai:macho-symlink",
                "value": json.dumps(
                    {"path": path, "target": target},
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            }
            for path, target, _identity in materialized.symlink_chain
        )
    result: dict[str, object] = {
        "type": "file",
        "bom-ref": ref,
        "name": Path(image.path).name,
        "version": "macho-" + ",".join(f"{arch}:{uuid}" for arch, uuid in image.uuids),
        "properties": properties,
    }
    if materialized is not None:
        result["hashes"] = [
            {
                "alg": "SHA-256",
                "content": materialized.content_identity.removeprefix("sha256:"),
            }
        ]
    return result


def _macho_ref(image: _MachOImage) -> str:
    identity = canonical_identity(
        {
            "macho_path": image.path,
            "macho_uuids": [list(item) for item in image.uuids],
            "materialized_file": (
                None
                if image.materialized_file is None
                else {
                    "resolved_path": image.materialized_file.resolved_path,
                    "content_identity": image.materialized_file.content_identity,
                    "symlink_chain": [
                        {"path": path, "target": target}
                        for path, target, _identity in (
                            image.materialized_file.symlink_chain
                        )
                    ],
                }
            ),
        }
    )
    return f"urn:literate-ai:macho:{identity.digest}"


def _macho_materialized_file(path: Path) -> _MachOMaterializedFile:
    """Bind a loader-visible Mach-O path to one stable regular file and link chain."""

    if not path.is_absolute():
        raise DependencyObservationError(
            "dependencies.macos-image-unsafe",
            f"materialized Mach-O image path is not absolute: {path}",
        )
    try:
        resolved_before = path.resolve(strict=True)
        chain_before = _symlink_chain_snapshot(path)
    except (OSError, RuntimeError) as exc:
        raise DependencyObservationError(
            "dependencies.macos-image-unsafe",
            f"cannot resolve materialized Mach-O image path: {path}",
        ) from exc
    if resolved_before.is_symlink() or not resolved_before.is_file():
        raise DependencyObservationError(
            "dependencies.macos-image-unsafe",
            f"materialized Mach-O image does not resolve to a regular file: {path}",
        )
    content_identity = _file_digest(resolved_before)
    try:
        resolved_after = path.resolve(strict=True)
        chain_after = _symlink_chain_snapshot(path)
    except (OSError, RuntimeError) as exc:
        raise DependencyObservationError(
            "dependencies.macos-image-changed",
            f"Mach-O symlink chain changed while resolving: {path}",
        ) from exc
    if resolved_after != resolved_before or chain_after != chain_before:
        raise DependencyObservationError(
            "dependencies.macos-image-changed",
            f"Mach-O symlink chain changed while resolving: {path}",
        )
    return _MachOMaterializedFile(str(resolved_before), content_identity, chain_before)
