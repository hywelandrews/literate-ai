"""Reviewed, exact registry coordination for registered native child updates."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from literate_ai._cache_lock import CacheLockError, exclusive_cache_lock
from literate_ai._filesystem import ensure_safe_directory, stat_is_link_or_reparse
from literate_ai.adapters.conversion_authority import (
    NATIVE_PROJECTS_FILE,
    NATIVE_PROJECTS_SCHEMA,
    ConversionAuthorityError,
    _named_file_matches,
    _native_project_roots,
    _require_no_child_publication,
    require_native_project_path,
)
from literate_ai.application.standard_lifecycle_rebind import (
    DistributionObserver,
    OriginObserver,
    PolicyLoader,
    StandardLifecycleRebindError,
    _validated_plan,
    apply_standard_lifecycle_rebind,
    plan_standard_lifecycle_rebind,
)
from literate_ai.contracts import (
    ProjectTestReceiptPolicy,
    StandardProjectLifecycleDriver,
    canonical_identity,
    canonical_json_bytes,
    load_current_standard_lifecycle_policy,
)
from literate_ai.projects import (
    DEFAULT_MAXIMUM_PROJECT_CONFIGURATION_BYTES,
    LoadedProject,
    ProjectConfigurationStore,
    ProjectError,
    load_project,
    parse_project_configuration,
    serialize_project_configuration,
)

REGISTERED_REBIND_PLAN_SCHEMA = "literate-ai/registered-child-rebind-plan@1"
REGISTERED_REGISTRY_REFRESH_PLAN_SCHEMA = (
    "literate-ai/registered-child-registry-refresh-plan@1"
)
REGISTERED_REGISTRY_REFRESH_SCHEMA = "literate-ai/registered-child-registry-refresh@1"
REGISTERED_REGISTRY_REFRESH_RECOVERY_SCHEMA = (
    "literate-ai/registered-child-registry-refresh-recovery@1"
)


def _error(code: str, message: str) -> None:
    raise StandardLifecycleRebindError("standard_rebind." + code, message)


def _digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _read(
    path: Path, *, maximum_bytes: int = DEFAULT_MAXIMUM_PROJECT_CONFIGURATION_BYTES
) -> bytes:
    named = path.lstat()
    if not stat.S_ISREG(named.st_mode) or stat_is_link_or_reparse(named):
        _error(
            "registered_metadata_invalid",
            "registered metadata must be a direct regular file",
        )
    # Nonblocking open prevents a raced-in FIFO from hanging a reviewed update.
    # NOFOLLOW closes the symlink race where the platform supports it.
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        content = stream.read(maximum_bytes + 1)
        after = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or len(content) > maximum_bytes
            or (before.st_size, before.st_mtime_ns)
            != (after.st_size, after.st_mtime_ns)
            or not _named_file_matches(path, stream.fileno(), before)
        ):
            _error("registered_metadata_changed", "registered project metadata changed")
    return content


@dataclass(frozen=True)
class _RegisteredChild:
    parent: LoadedProject
    child: Path
    registry: bytes
    manifest: bytes
    parent_manifest: bytes
    context: dict[str, str]


def _capture(parent_path: Path, child_path: Path) -> _RegisteredChild:
    try:
        return _capture_unchecked(parent_path, child_path)
    except StandardLifecycleRebindError:
        raise
    except (ConversionAuthorityError, ProjectError, OSError, ValueError) as exc:
        raise StandardLifecycleRebindError(
            "standard_rebind.registered_metadata_invalid",
            "registered parent or child metadata is stale, unavailable or unsafe",
        ) from exc


def _capture_unchecked(parent_path: Path, child_path: Path) -> _RegisteredChild:
    if parent_path.is_symlink():
        _error("registered_metadata_invalid", "registered parent must not be a symlink")
    parent_snapshot = ProjectConfigurationStore(parent_path).read()
    parent = LoadedProject(parent_snapshot.root, parent_snapshot.definition)
    absolute_child = child_path.absolute()
    try:
        relative = absolute_child.relative_to(parent_path.absolute())
    except ValueError:
        relative = absolute_child.relative_to(parent.root)
    child = parent.root / relative
    require_native_project_path(parent, ProjectConfigurationStore.manifest_path(child))
    registry_path = parent.context.framework_path(NATIVE_PROJECTS_FILE)
    registry = _read(registry_path)
    roots = _native_project_roots(parent)
    if _read(registry_path) != registry:
        _error("registered_metadata_changed", "registry changed during observation")
    child_snapshot = ProjectConfigurationStore.discover(child)
    if child_snapshot is not None:
        child = child_snapshot.root
    if child not in roots:
        _error(
            "child_not_registered", "selected child is not registered by this parent"
        )
    manifest = _read(ProjectConfigurationStore.manifest_path(child))
    parent_manifest = _read(ProjectConfigurationStore.manifest_path(parent.root))
    entry = next(
        item
        for item in json.loads(registry)["projects"]
        if parent.root.joinpath(*Path(item["path"]).parts) == child
    )
    definition_identity = canonical_identity(json.loads(manifest)).uri
    if (
        parent_manifest != parent_snapshot.content
        or definition_identity != entry["project_definition_identity"]
        or parse_project_configuration(manifest).project_id != entry["project_id"]
    ):
        _error(
            "registered_metadata_changed", "parent or child changed during observation"
        )
    return _RegisteredChild(
        parent,
        child,
        registry,
        manifest,
        parent_manifest,
        {
            "parent_project_id": parent.definition.project_id,
            "parent_configuration_identity": _digest(parent_manifest),
            "registry_identity": _digest(registry),
            "child_path": entry["path"],
            "child_configuration_identity": _digest(manifest),
            "child_definition_identity": definition_identity,
        },
    )


def _parent_for_native_child_candidate(candidate: Path) -> Path | None:
    if (
        candidate.parent.name != "native-projects"
        or candidate.parent.parent.name != ".literate"
    ):
        return None
    framework_root = candidate.parent.parent.parent
    registry = framework_root / NATIVE_PROJECTS_FILE
    if not (registry.exists() or registry.is_symlink()):
        return None
    if framework_root.name == "litai":
        parent = framework_root.parent
        if ProjectConfigurationStore.context(parent).framework_root == framework_root:
            return parent
    return framework_root


def registered_parent_for_child(project: Path) -> Path | None:
    """Identify a direct registered-child location without accepting registry drift."""
    lexical = project.absolute()
    for candidate in (lexical, *lexical.parents):
        parent = _parent_for_native_child_candidate(candidate)
        if parent is not None:
            return parent
    snapshot = ProjectConfigurationStore.discover(project)
    if snapshot is None:
        return None
    return _parent_for_native_child_candidate(snapshot.root)


def plan_registered_standard_rebind(
    parent: Path,
    child: Path,
    *,
    distribution_observer: DistributionObserver,
    origin_observer: OriginObserver,
    policy_loader: PolicyLoader = load_current_standard_lifecycle_policy,
) -> dict[str, object]:
    captured = _capture(parent, child)
    rebind = plan_standard_lifecycle_rebind(
        captured.child,
        distribution_observer=distribution_observer,
        origin_observer=origin_observer,
        policy_loader=policy_loader,
    )
    if _capture(parent, child).context != captured.context:
        _error("registered_metadata_changed", "parent or child changed while planning")
    result: dict[str, object] = {
        "schema": REGISTERED_REBIND_PLAN_SCHEMA,
        "registration": captured.context,
        "rebind": rebind,
    }
    result["identity"] = canonical_identity(result).uri
    return result


def _replace_metadata(
    parent: LoadedProject, path: Path, previous: bytes, content: bytes
) -> None:
    require_native_project_path(parent, path)
    if _read(path) != previous:
        _error("registered_metadata_changed", "metadata changed before replacement")
    if content == previous:
        return
    mode = stat.S_IMODE(path.stat().st_mode)
    descriptor, temporary = tempfile.mkstemp(prefix=".native-update.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.chmod(temporary, mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        require_native_project_path(parent, path)
        if _read(path) != previous:
            _error("registered_metadata_changed", "metadata changed during replacement")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply_registered_standard_rebind(
    parent: Path,
    child: Path,
    plan: dict[str, object],
    *,
    authorize_rebind: bool,
    distribution_observer: DistributionObserver,
    origin_observer: OriginObserver,
    policy_loader: PolicyLoader = load_current_standard_lifecycle_policy,
) -> dict[str, object]:
    if authorize_rebind is not True:
        _error("authorization_required", "apply requires --authorize-rebind")
    if (
        set(plan) != {"schema", "registration", "rebind", "identity"}
        or plan.get("schema") != REGISTERED_REBIND_PLAN_SCHEMA
        or canonical_identity({k: v for k, v in plan.items() if k != "identity"}).uri
        != plan.get("identity")
        or not isinstance(plan.get("rebind"), dict)
    ):
        _error("plan_invalid", "registered-child rebind plan is invalid")
    initial = _capture(parent, child)
    registry_path = initial.parent.context.framework_path(NATIVE_PROJECTS_FILE)
    try:
        with exclusive_cache_lock(registry_path.with_suffix(".lock")):
            captured = _capture(parent, child)
            if captured.context != plan["registration"]:
                _error(
                    "registered_metadata_changed", "reviewed parent or child changed"
                )
            return _apply_locked(
                captured,
                plan,
                distribution_observer=distribution_observer,
                origin_observer=origin_observer,
                policy_loader=policy_loader,
            )
    except CacheLockError as exc:
        raise StandardLifecycleRebindError(
            "standard_rebind.registry_locked",
            "native registry is already being updated",
        ) from exc


def _retain_rebind_metadata(
    captured: _RegisteredChild,
    plan: dict[str, object],
    manifest: bytes,
    registry: bytes,
) -> dict[str, str]:
    """Keep original metadata as history, never as current qualification evidence."""
    document = {
        "schema": "literate-ai/registered-child-rebind-recovery@1",
        "plan": plan,
        "before": {
            "child_manifest_base64": base64.b64encode(captured.manifest).decode(
                "ascii"
            ),
            "registry_base64": base64.b64encode(captured.registry).decode("ascii"),
        },
        "after": {
            "child_manifest_base64": base64.b64encode(manifest).decode("ascii"),
            "registry_base64": base64.b64encode(registry).decode("ascii"),
        },
    }
    identity = canonical_identity(document).uri
    path = captured.parent.context.framework_path(
        Path(".literate/native-updates") / (str(plan["identity"])[7:23] + ".json")
    )
    relative = path.relative_to(captured.parent.root)
    require_native_project_path(captured.parent, path)
    ensure_safe_directory(path.parent)
    content = canonical_json_bytes(document) + b"\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".rebind.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        require_native_project_path(captured.parent, path)
        # Publish the complete record without overwriting prior retained history.
        os.link(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"path": relative.as_posix(), "identity": identity}


def _apply_locked(
    captured: _RegisteredChild,
    plan: dict[str, object],
    *,
    distribution_observer: DistributionObserver,
    origin_observer: OriginObserver,
    policy_loader: PolicyLoader,
) -> dict[str, object]:
    parent = captured.parent
    child = captured.child
    registry_path = parent.context.framework_path(NATIVE_PROJECTS_FILE)
    manifest_path = ProjectConfigurationStore.manifest_path(child)
    rebind = _validated_plan(plan["rebind"])
    proposed = replace(
        parse_project_configuration(captured.manifest),
        lifecycle_driver=StandardProjectLifecycleDriver.from_dict(
            rebind["proposed_binding"]
        ),
        test_receipt_policy=ProjectTestReceiptPolicy.from_dict(
            rebind["proposed_receipt_policy"]
        ),
    )
    updated_manifest = (
        serialize_project_configuration(proposed)
        if rebind["change_required"]
        else captured.manifest
    )
    updated_registry: bytes | None = None
    recovery: dict[str, str] | None = None
    try:
        result = apply_standard_lifecycle_rebind(
            child,
            plan["rebind"],
            authorize_rebind=True,
            distribution_observer=distribution_observer,
            origin_observer=origin_observer,
            policy_loader=policy_loader,
        )
        observed_manifest = _read(manifest_path)
        if observed_manifest != updated_manifest:
            _error(
                "registered_metadata_changed",
                "rebound child changed before registration",
            )
        definition = json.loads(updated_manifest)
        # Bind the returned exact child configuration, never arbitrary later edits.
        if _digest(updated_manifest) != result["project_configuration_identity"]:
            _error(
                "registered_metadata_changed",
                "rebound child changed before registration",
            )
        if (
            _read(ProjectConfigurationStore.manifest_path(parent.root))
            != captured.parent_manifest
            or _read(registry_path) != captured.registry
        ):
            _error("registered_metadata_changed", "parent changed during child update")
        registry = json.loads(captured.registry)
        for entry in registry["projects"]:
            if entry["path"] == captured.context["child_path"]:
                entry["project_definition_identity"] = canonical_identity(
                    definition
                ).uri
        updated_registry = (
            captured.registry
            if registry == json.loads(captured.registry)
            else canonical_json_bytes(registry) + b"\n"
        )
        _replace_metadata(parent, registry_path, captured.registry, updated_registry)
        _native_project_roots(parent)
        if rebind["change_required"]:
            recovery = _retain_rebind_metadata(
                captured, plan, updated_manifest, updated_registry
            )
    except BaseException:
        try:
            current_manifest = _read(manifest_path)
            if current_manifest != captured.manifest:
                canonical_previous = serialize_project_configuration(
                    parse_project_configuration(captured.manifest)
                )
                expected = (
                    canonical_previous
                    if current_manifest == canonical_previous
                    else updated_manifest
                )
                _replace_metadata(parent, manifest_path, expected, captured.manifest)
            current_registry = _read(registry_path)
            if current_registry != captured.registry:
                if updated_registry is None:
                    _error(
                        "registered_metadata_changed",
                        "registry changed before rollback",
                    )
                _replace_metadata(
                    parent, registry_path, updated_registry, captured.registry
                )
        except (OSError, ValueError, ConversionAuthorityError, ProjectError) as exc:
            raise StandardLifecycleRebindError(
                "standard_rebind.registered_rollback_failed",
                "registered-child update failed; concurrent metadata blocked rollback",
            ) from exc
        raise
    result = {
        **result,
        "plan_identity": plan["identity"],
        "registration": {
            "previous_registry_identity": captured.context["registry_identity"],
            "registry_identity": _digest(updated_registry),
            "child_path": captured.context["child_path"],
        },
    }
    if recovery is not None:
        result["recovery"] = recovery
    result.pop("identity", None)
    result["identity"] = canonical_identity(result).uri
    return result


@dataclass(frozen=True)
class _RegisteredRegistryRefresh:
    parent: LoadedProject
    child: Path
    registry_path: Path
    registry: bytes
    proposed_registry: bytes
    manifest: bytes
    parent_manifest: bytes
    child_path: str
    child_project_id: str
    recorded_definition_identity: str
    observed_definition_identity: str
    change_required: bool
    plan_fields: dict[str, object]


def _capture_registry_refresh(
    parent_path: Path, child_path: Path
) -> _RegisteredRegistryRefresh:
    try:
        return _capture_registry_refresh_unchecked(parent_path, child_path)
    except StandardLifecycleRebindError:
        raise
    except (
        ConversionAuthorityError,
        ProjectError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        json.JSONDecodeError,
    ) as exc:
        raise StandardLifecycleRebindError(
            "standard_rebind.registered_metadata_invalid",
            "registered parent or child metadata is stale, unavailable or unsafe",
        ) from exc


def _capture_registry_refresh_unchecked(
    parent_path: Path, child_path: Path
) -> _RegisteredRegistryRefresh:
    if parent_path.is_symlink():
        _error("registered_metadata_invalid", "registered parent must not be a symlink")
    parent_snapshot = ProjectConfigurationStore(parent_path).read()
    parent = LoadedProject(parent_snapshot.root, parent_snapshot.definition)
    _require_no_child_publication(parent.root)
    registry_path = parent.context.framework_path(NATIVE_PROJECTS_FILE)
    require_native_project_path(parent, registry_path)
    if (
        not registry_path.exists()
        or registry_path.is_symlink()
        or not registry_path.is_file()
    ):
        _error(
            "registered_metadata_invalid",
            "native project registry is missing, unsafe, or invalid",
        )
    registry_bytes = _read(registry_path)
    parent_manifest = _read(ProjectConfigurationStore.manifest_path(parent.root))
    if parent_manifest != parent_snapshot.content:
        _error("registered_metadata_changed", "parent changed during observation")
    registry_data = json.loads(registry_bytes)
    if (
        not isinstance(registry_data, dict)
        or set(registry_data) != {"schema", "projects"}
        or registry_data["schema"] != NATIVE_PROJECTS_SCHEMA
        or not isinstance(registry_data["projects"], list)
    ):
        _error(
            "registered_metadata_invalid",
            "native project registry is missing, unsafe, or invalid",
        )

    absolute_child = child_path.absolute()
    try:
        relative = absolute_child.relative_to(parent_path.absolute())
    except ValueError:
        relative = absolute_child.relative_to(parent.root)
    candidate_child = parent.root / relative
    require_native_project_path(parent, candidate_child)
    child_manifest_path = ProjectConfigurationStore.manifest_path(candidate_child)
    require_native_project_path(parent, child_manifest_path)
    child_snapshot = ProjectConfigurationStore.discover(candidate_child)
    if child_snapshot is not None:
        candidate_child = child_snapshot.root
    require_native_project_path(parent, candidate_child)
    child_project = load_project(candidate_child)
    if child_project.root != candidate_child.resolve(strict=True):
        _error("registered_metadata_invalid", "selected child path is unsafe")
    child_manifest_path = ProjectConfigurationStore.manifest_path(child_project.root)
    require_native_project_path(parent, child_manifest_path)
    child_manifest = _read(child_manifest_path)
    parsed_child = parse_project_configuration(child_manifest)
    child_definition_value = json.loads(child_manifest)
    observed_definition_identity = canonical_identity(child_definition_value).uri

    expected_parent_posix = PurePosixPath(
        parent.context.framework_path(".literate/native-projects")
        .relative_to(parent.root)
        .as_posix()
    )
    seen_paths: set[str] = set()
    seen_ids: set[str] = set()
    selected_entry: dict[str, str] | None = None
    drifted_others: list[str] = []
    for entry in registry_data["projects"]:
        if not isinstance(entry, dict) or set(entry) != {
            "path",
            "project_id",
            "project_definition_identity",
        }:
            _error(
                "registered_metadata_invalid",
                "native project registry contains an invalid entry",
            )
        entry_rel = entry["path"]
        rel_posix = PurePosixPath(entry_rel) if isinstance(entry_rel, str) else None
        if (
            rel_posix is None
            or entry_rel != rel_posix.as_posix()
            or "\\" in entry_rel
            or rel_posix.parent != expected_parent_posix
            or rel_posix.name in {"", ".", ".."}
            or entry_rel in seen_paths
        ):
            _error(
                "registered_metadata_invalid",
                "native project registry contains an unsafe child path",
            )
        entry_id = entry["project_id"]
        if not isinstance(entry_id, str) or not entry_id or entry_id in seen_ids:
            _error(
                "registered_metadata_invalid",
                "native project registry contains an invalid or duplicate project_id",
            )
        entry_root = parent.root.joinpath(*Path(entry_rel).parts)
        require_native_project_path(parent, entry_root)
        entry_project = load_project(entry_root)
        if entry_project.root != entry_root.resolve(strict=True):
            _error(
                "registered_metadata_invalid",
                "registered child root could not be resolved directly",
            )
        if entry_project.definition.project_id != entry_id:
            _error(
                "registered_metadata_invalid",
                "registered child project_id does not match registry entry",
            )
        seen_paths.add(entry_rel)
        seen_ids.add(entry_id)
        if entry_project.root == child_project.root:
            if parsed_child.project_id != entry_id:
                _error(
                    "registered_metadata_invalid",
                    "selected child project_id changed",
                )
            selected_entry = entry
        else:
            other_manifest_path = ProjectConfigurationStore.manifest_path(
                entry_project.root
            )
            require_native_project_path(parent, other_manifest_path)
            other_manifest = _read(other_manifest_path)
            other_identity = canonical_identity(json.loads(other_manifest)).uri
            if other_identity != entry["project_definition_identity"]:
                drifted_others.append(entry_rel)

    if selected_entry is None:
        _error(
            "child_not_registered",
            "selected child is not registered by this parent",
        )
    if drifted_others:
        _error(
            "other_child_drifted",
            f"unrelated registered child drifted: {drifted_others[0]}",
        )

    recorded_definition_identity = selected_entry["project_definition_identity"]
    change_required = recorded_definition_identity != observed_definition_identity
    proposed_data = json.loads(registry_bytes)
    for item in proposed_data["projects"]:
        if item["path"] == selected_entry["path"]:
            item["project_definition_identity"] = observed_definition_identity
    proposed_registry = (
        canonical_json_bytes(proposed_data) + b"\n"
        if change_required
        else registry_bytes
    )

    if (
        _read(registry_path) != registry_bytes
        or _read(child_manifest_path) != child_manifest
        or _read(ProjectConfigurationStore.manifest_path(parent.root))
        != parent_manifest
    ):
        _error(
            "registered_metadata_changed", "parent or child changed during observation"
        )

    plan_fields: dict[str, object] = {
        "schema": REGISTERED_REGISTRY_REFRESH_PLAN_SCHEMA,
        "parent_project_id": parent.definition.project_id,
        "parent_configuration_identity": _digest(parent_manifest),
        "registry_identity": _digest(registry_bytes),
        "child_path": selected_entry["path"],
        "child_project_id": selected_entry["project_id"],
        "child_configuration_identity": _digest(child_manifest),
        "recorded_project_definition_identity": recorded_definition_identity,
        "observed_project_definition_identity": observed_definition_identity,
        "change_required": change_required,
        "proposed_registry_identity": _digest(proposed_registry),
    }
    return _RegisteredRegistryRefresh(
        parent=parent,
        child=child_project.root,
        registry_path=registry_path,
        registry=registry_bytes,
        proposed_registry=proposed_registry,
        manifest=child_manifest,
        parent_manifest=parent_manifest,
        child_path=selected_entry["path"],
        child_project_id=selected_entry["project_id"],
        recorded_definition_identity=recorded_definition_identity,
        observed_definition_identity=observed_definition_identity,
        change_required=change_required,
        plan_fields=plan_fields,
    )


def plan_registered_native_registry_refresh(
    parent: Path,
    child: Path,
) -> dict[str, object]:
    """Plan a reviewed refresh of one child's parent-registry identity."""

    captured = _capture_registry_refresh(parent, child)
    result = dict(captured.plan_fields)
    result["identity"] = canonical_identity(result).uri
    return result


def _retain_registry_refresh_metadata(
    captured: _RegisteredRegistryRefresh,
    plan: dict[str, object],
    updated_registry: bytes,
) -> dict[str, str]:
    document = {
        "schema": REGISTERED_REGISTRY_REFRESH_RECOVERY_SCHEMA,
        "plan": plan,
        "before": {
            "child_manifest_base64": base64.b64encode(captured.manifest).decode(
                "ascii"
            ),
            "registry_base64": base64.b64encode(captured.registry).decode("ascii"),
        },
        "after": {
            "child_manifest_base64": base64.b64encode(captured.manifest).decode(
                "ascii"
            ),
            "registry_base64": base64.b64encode(updated_registry).decode("ascii"),
        },
    }
    identity = canonical_identity(document).uri
    updates_dir = captured.parent.context.framework_path(".literate/native-updates")
    path = updates_dir / (str(plan["identity"])[7:23] + ".json")
    require_native_project_path(captured.parent, path)
    ensure_safe_directory(path.parent)
    content = canonical_json_bytes(document) + b"\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".refresh.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        require_native_project_path(captured.parent, path)
        os.link(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {
        "path": path.relative_to(captured.parent.root).as_posix(),
        "identity": identity,
    }


def apply_registered_native_registry_refresh(
    parent: Path,
    child: Path,
    plan: dict[str, object],
    *,
    authorize_refresh: bool,
) -> dict[str, object]:
    """Atomically apply one reviewed parent-registry identity refresh."""

    if authorize_refresh is not True:
        _error("authorization_required", "apply requires --authorize-refresh")
    expected_keys = {
        "schema",
        "parent_project_id",
        "parent_configuration_identity",
        "registry_identity",
        "child_path",
        "child_project_id",
        "child_configuration_identity",
        "recorded_project_definition_identity",
        "observed_project_definition_identity",
        "change_required",
        "proposed_registry_identity",
        "identity",
    }
    if (
        not isinstance(plan, dict)
        or set(plan) != expected_keys
        or plan.get("schema") != REGISTERED_REGISTRY_REFRESH_PLAN_SCHEMA
        or canonical_identity({k: v for k, v in plan.items() if k != "identity"}).uri
        != plan.get("identity")
    ):
        _error("plan_invalid", "registered-child registry refresh plan is invalid")

    initial = _capture_registry_refresh(parent, child)
    try:
        with exclusive_cache_lock(initial.registry_path.with_suffix(".lock")):
            captured = _capture_registry_refresh(parent, child)
            if captured.plan_fields != {
                k: v for k, v in plan.items() if k != "identity"
            }:
                _error(
                    "registered_metadata_changed",
                    "reviewed parent, registry, or child changed",
                )
            return _apply_registry_refresh_locked(captured, plan)
    except CacheLockError as exc:
        raise StandardLifecycleRebindError(
            "standard_rebind.registry_locked",
            "native registry is already being updated",
        ) from exc


def _apply_registry_refresh_locked(
    captured: _RegisteredRegistryRefresh,
    plan: dict[str, object],
) -> dict[str, object]:
    parent = captured.parent
    registry_path = captured.registry_path
    updated_registry = captured.proposed_registry
    recovery: dict[str, str] | None = None
    try:
        if captured.change_required:
            _replace_metadata(
                parent, registry_path, captured.registry, updated_registry
            )
            _native_project_roots(parent)
            recovery = _retain_registry_refresh_metadata(
                captured, plan, updated_registry
            )
        else:
            _native_project_roots(parent)
    except BaseException:
        try:
            current_registry = _read(registry_path)
            if current_registry != captured.registry:
                _replace_metadata(
                    parent, registry_path, updated_registry, captured.registry
                )
        except (OSError, ValueError, ConversionAuthorityError, ProjectError) as exc:
            raise StandardLifecycleRebindError(
                "standard_rebind.registered_rollback_failed",
                "registered-child registry refresh failed; concurrent metadata "
                "blocked rollback",
            ) from exc
        raise
    result: dict[str, object] = {
        "schema": REGISTERED_REGISTRY_REFRESH_SCHEMA,
        "plan_identity": plan["identity"],
        "changed": captured.change_required,
        "child_path": captured.child_path,
        "child_project_id": captured.child_project_id,
        "previous_project_definition_identity": captured.recorded_definition_identity,
        "project_definition_identity": captured.observed_definition_identity,
        "registration": {
            "previous_registry_identity": _digest(captured.registry),
            "registry_identity": _digest(updated_registry),
            "child_path": captured.child_path,
        },
    }
    if recovery is not None:
        result["recovery"] = recovery
    result["identity"] = canonical_identity(result).uri
    return result
