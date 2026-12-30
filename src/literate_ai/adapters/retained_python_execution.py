"""Check, materialization, prospective qualification, retirement, and admission.

Executes retained Python consumers strictly inside disposable workspaces with
the isolated -I -S -B launcher, verifies module origins and non-empty test
execution, and separates prospective qualification from acknowledged retirement.
"""

from __future__ import annotations

import copy
import hashlib
import os
import stat
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from literate_ai._filesystem import (
    path_is_link_or_reparse,
    require_safe_directory,
)
from literate_ai.adapters.dependencies.python_source import PythonSourceAuthority
from literate_ai.adapters.dependencies.python_target import PythonWheelTarget
from literate_ai.adapters.harness_inventory import (
    HarnessBaselineError,
    copy_retained_source_tree,
    execute_retained_harness,
    observe_retained_tree,
)
from literate_ai.adapters.lifecycle.standard_python import StandardPythonBuildBinding
from literate_ai.adapters.retained_python_authority import (
    RETAINED_PYTHON_BRIDGE_FILE,
    RetainedPythonBridgeError,
    _fail,
    _parse_strict_json_object,
    _read_regular_bytes,
    _require_safe_relative_path,
    reopen_retained_python_bridge,
)
from literate_ai.adapters.retained_python_runtime import (
    build_isolated_python_launcher,
    materialize_retained_python_destinations,
    materialize_verified_python_providers,
    observe_retained_python_interpreter,
    verify_consumer_no_shadowing,
    verify_sealed_python_import_origins,
)
from literate_ai.contracts import (
    BlobRef,
    ContentIdentity,
)
from literate_ai.contracts.retained_python import (
    RetainedPythonBridgeReceipt,
    RetainedPythonFileDelta,
    RetainedPythonSourceRetirement,
)
from literate_ai.projects import LoadedProject
from literate_ai.storage import canonical_json_bytes

_MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
_MAX_DELTA_FILE_BYTES = 16 * 1024 * 1024


def _file_signature(path: Path) -> tuple[int, ...]:
    st = path.lstat()
    return (
        st.st_dev,
        st.st_ino,
        st.st_mode,
        st.st_size,
        st.st_mtime_ns,
        st.st_ctime_ns,
        st.st_nlink,
    )


def _resolve_delta_after_bytes(
    delta: RetainedPythonFileDelta,
    *,
    delta_blobs: Mapping[str, bytes] | None,
    delta_blobs_dir: Path | None,
) -> bytes | None:
    if delta.after is None:
        return None
    data: bytes | None = None
    if delta_blobs is not None and delta.path in delta_blobs:
        data = delta_blobs[delta.path]
    elif delta_blobs is not None and delta.after.digest in delta_blobs:
        data = delta_blobs[delta.after.digest]
    elif delta_blobs_dir is not None:
        by_sha = delta_blobs_dir / delta.after.digest
        by_rel = delta_blobs_dir.joinpath(*PurePosixPath(delta.path).parts)
        if by_sha.exists():
            data = _read_regular_bytes(
                by_sha,
                max_bytes=_MAX_DELTA_FILE_BYTES,
                code="retained_python.delta_blob_invalid",
                expected_blob=delta.after,
            )
        elif by_rel.exists():
            data = _read_regular_bytes(
                by_rel,
                max_bytes=_MAX_DELTA_FILE_BYTES,
                code="retained_python.delta_blob_invalid",
                expected_blob=delta.after,
            )
    if data is None:
        _fail(
            "retained_python.delta_blob_missing",
            f"missing after-bytes for file delta {delta.path!r} ({delta.after.digest})",
        )
    if (
        len(data) != delta.after.size
        or hashlib.sha256(data).hexdigest() != delta.after.digest
    ):
        _fail(
            "retained_python.delta_blob_mismatch",
            f"after-bytes for file delta {delta.path!r} do not match pinned BlobRef",
        )
    return data


def _verify_file_matches_blob(
    root: Path,
    relative: str,
    expected: BlobRef | None,
    *,
    code: str,
) -> Path:
    target = _require_safe_relative_path(root, relative, code=code)
    if expected is None:
        if target.exists() or target.is_symlink():
            _fail(code, f"expected path {relative!r} to be absent")
        return target
    _read_regular_bytes(
        target,
        max_bytes=_MAX_DELTA_FILE_BYTES,
        code=code,
        expected_blob=expected,
    )
    return target


def _write_atomic_file(path: Path, data: bytes, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    require_safe_directory(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".litai-py-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            if os.name != "nt":
                os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _check_destination_safe(project: LoadedProject, destination_root: Path) -> Path:
    if path_is_link_or_reparse(destination_root):
        _fail(
            "retained_python.destination_unsafe",
            f"materialization destination cannot be a symlink: {destination_root}",
        )
    if not destination_root.exists() or not destination_root.is_dir():
        _fail(
            "retained_python.destination_missing",
            "materialization destination must be an existing directory: "
            f"{destination_root}",
        )
    resolved = destination_root.resolve(strict=True)
    for metadata_dir in (
        (project.root / ".literate").resolve(strict=False),
        project.context.framework_path(".literate").resolve(strict=False),
    ):
        if resolved == metadata_dir or resolved.is_relative_to(metadata_dir):
            _fail(
                "retained_python.destination_forbidden",
                "materialization destination cannot reside inside .literate/",
            )
    return resolved


def check_retained_python_bridge(
    project: LoadedProject,
    *,
    binding_path: Path | None = None,
    workspace_plan_path: Path | None = None,
    qualification_archive_path: Path | None = None,
    https_base_url: str | None = None,
    https_token_env: str | None = None,
    offline: bool | None = None,
    wheel_target: PythonWheelTarget | None = None,
    dependency_authorities: dict[
        str, tuple[StandardPythonBuildBinding, PythonSourceAuthority]
    ]
    | None = None,
) -> dict[str, object]:
    """Read-only verification of a retained Python bridge with zero side effects."""

    authority = reopen_retained_python_bridge(
        project,
        binding_path=binding_path,
        workspace_plan_path=workspace_plan_path,
        qualification_archive_path=qualification_archive_path,
        https_base_url=https_base_url,
        https_token_env=https_token_env,
        offline=offline,
        wheel_target=wheel_target,
        dependency_authorities=dependency_authorities,
    )
    return {
        "schema": "literate-ai/retained-python-check@1",
        "state": "verified",
        "importer_project_id": authority.importer_project_id,
        "authority_identity": authority.authority_identity.uri,
        "binding_identity": authority.binding.identity.uri,
        "workspace_plan_identity": authority.workspace_plan.identity.uri,
        "artifact_source_mode": authority.workspace_plan.artifact_source_mode,
        "offline": authority.offline,
        "providers": [
            {
                "provider_project_id": p.binding.provider_project_id,
                "provider_path": p.binding.provider_path,
                "package_root": p.binding.package_root,
                "artifact_kind": p.binding.artifact_kind,
                "provider_identity": p.identity.uri,
                "package_files_identity": p.package_files_identity.uri,
                "file_count": len(p.files),
                "top_level_packages": list(p.top_level_packages),
            }
            for p in authority.providers
        ],
    }


def materialize_retained_python_bridge(
    project: LoadedProject,
    *,
    destination_root: Path,
    binding_path: Path | None = None,
    workspace_plan_path: Path | None = None,
    qualification_archive_path: Path | None = None,
    https_base_url: str | None = None,
    https_token_env: str | None = None,
    offline: bool | None = None,
    wheel_target: PythonWheelTarget | None = None,
    dependency_authorities: dict[
        str, tuple[StandardPythonBuildBinding, PythonSourceAuthority]
    ]
    | None = None,
) -> dict[str, object]:
    """Transactionally materialize verified Python providers to a disposable root."""

    authority = reopen_retained_python_bridge(
        project,
        binding_path=binding_path,
        workspace_plan_path=workspace_plan_path,
        qualification_archive_path=qualification_archive_path,
        https_base_url=https_base_url,
        https_token_env=https_token_env,
        offline=offline,
        wheel_target=wheel_target,
        dependency_authorities=dependency_authorities,
    )
    resolved_dest = _check_destination_safe(project, destination_root)
    impl_resolved = authority.implementation_root.resolve(strict=True)
    if resolved_dest == impl_resolved or resolved_dest.is_relative_to(impl_resolved):
        _fail(
            "retained_python.destination_forbidden",
            "materialization destination cannot target authored implementation source",
        )
    materialized = materialize_retained_python_destinations(resolved_dest, authority)
    # Reverify authority custody after publication.
    rechecked = reopen_retained_python_bridge(
        project,
        binding_path=binding_path,
        workspace_plan_path=workspace_plan_path,
        qualification_archive_path=qualification_archive_path,
        https_base_url=https_base_url,
        https_token_env=https_token_env,
        offline=offline,
        wheel_target=wheel_target,
        dependency_authorities=dependency_authorities,
    )
    if rechecked.authority_identity != authority.authority_identity:
        _fail(
            "retained_python.custody_changed",
            "provider or binding authority changed during materialization",
        )
    materialized.require_unchanged()
    return {
        "schema": "literate-ai/retained-python-materialization-report@1",
        "state": "materialized",
        "destination_root": str(resolved_dest),
        "authority_identity": authority.authority_identity.uri,
        "materialization_identity": materialized.materialization_identity.uri,
        "providers": [
            {
                "provider_project_id": provider.binding.provider_project_id,
                "package_root": provider.binding.package_root,
                "path": str(tree.root),
                "package_files_identity": provider.package_files_identity.uri,
            }
            for provider, tree in materialized.providers
        ],
    }


def _inventory_with_prospective_scope(
    inventory: dict[str, object],
    *,
    retired_paths: tuple[str, ...],
    file_deltas: tuple[RetainedPythonFileDelta, ...],
) -> dict[str, object]:
    """Adjust disposable source_scope only for explicit retired/delta paths."""

    updated = copy.deepcopy(inventory)
    scope = updated.get("source_scope")
    if isinstance(scope, dict):
        include_files = scope.get("files")
        if isinstance(include_files, list):
            retired_set = set(retired_paths)
            next_files = [p for p in include_files if p not in retired_set]
            for delta in file_deltas:
                if delta.after is None:
                    next_files = [p for p in next_files if p != delta.path]
                elif delta.path not in next_files:
                    next_files.append(delta.path)
            scope["files"] = sorted(set(next_files))
    return updated


def _extract_passed_test_count(
    report: dict[str, object],
) -> tuple[tuple[str, ...], int]:
    phases = report.get("phases")
    if not isinstance(phases, list) or not phases:
        _fail(
            "retained_python.no_phases_executed",
            "sealed Python workspace qualification executed no harness stages",
        )
    executed_stages: list[str] = []
    total_tests = 0
    for phase in phases:
        if not isinstance(phase, dict):
            continue
        stage_id = str(phase.get("phase", ""))
        if stage_id:
            executed_stages.append(stage_id)
        if stage_id.split(".", 1)[0] != "test":
            continue
        collection = phase.get("test_collection")
        if not isinstance(collection, dict) or collection.get("state") != "nonempty":
            _fail(
                "retained_python.test_count_unreported",
                f"test stage {stage_id!r} did not report exact non-empty test count",
            )
        passed = collection.get("passed")
        nonpassing = sum(
            int(collection.get(k) or 0) for k in ("failed", "skipped", "known_failed")
        )
        if not isinstance(passed, int) or passed < 1 or nonpassing != 0:
            _fail(
                "retained_python.tests_not_all_passing",
                f"test stage {stage_id!r} reported passed={passed}, "
                f"nonpassing={nonpassing}",
            )
        total_tests += passed
    if total_tests < 1:
        _fail(
            "retained_python.zero_tests_executed",
            "sealed Python workspace qualification executed zero passing tests",
        )
    return tuple(sorted(set(executed_stages))), total_tests


def admit_retained_python_bridge(
    project: LoadedProject,
    *,
    allow_host_execution: bool,
    prospective: bool,
    acknowledge_source_retirement: bool = False,
    binding_path: Path | None = None,
    workspace_plan_path: Path | None = None,
    qualification_archive_path: Path | None = None,
    https_base_url: str | None = None,
    https_token_env: str | None = None,
    offline: bool | None = None,
    wheel_target: PythonWheelTarget | None = None,
    dependency_authorities: dict[
        str, tuple[StandardPythonBuildBinding, PythonSourceAuthority]
    ]
    | None = None,
    delta_blobs: Mapping[str, bytes] | None = None,
    delta_blobs_dir: Path | None = None,
    source_retirement_identity: ContentIdentity | None = None,
    receipt_output_path: Path | None = None,
    python_executable: Path | str | None = None,
    timeout_seconds: int = 120,
) -> RetainedPythonBridgeReceipt:
    """Qualify a retained Python consumer in a disposable sealed workspace."""

    if not allow_host_execution:
        _fail(
            "retained_python.execution_not_authorized",
            "retained Python admission requires explicit --allow-host-execution",
        )
    if not prospective and not acknowledge_source_retirement:
        _fail(
            "retained_python.retirement_not_acknowledged",
            "post-retirement admission requires explicit "
            "--acknowledge-source-retirement",
        )

    authority = reopen_retained_python_bridge(
        project,
        binding_path=binding_path,
        workspace_plan_path=workspace_plan_path,
        qualification_archive_path=qualification_archive_path,
        https_base_url=https_base_url,
        https_token_env=https_token_env,
        offline=offline,
        wheel_target=wheel_target,
        dependency_authorities=dependency_authorities,
    )
    plan = authority.workspace_plan
    interpreter = observe_retained_python_interpreter(
        python_executable, expected=plan.interpreter
    )

    real_tree_before = observe_retained_tree(
        authority.implementation_root, authority.source_scope
    )
    consumer_source_tree_id = ContentIdentity.parse_uri(
        str(real_tree_before["source_tree"]["identity"])
    )

    # Validate delta payloads before touching any disposable workspace.
    resolved_deltas: list[tuple[RetainedPythonFileDelta, bytes | None]] = []
    if prospective:
        for retired_rel in plan.prospective_retired_paths:
            retired_real = _require_safe_relative_path(
                authority.implementation_root,
                retired_rel,
                code="retained_python.prospective_retired_missing",
            )
            if not retired_real.is_file() or path_is_link_or_reparse(retired_real):
                _fail(
                    "retained_python.prospective_retired_missing",
                    "prospective retired path does not exist as a regular file: "
                    f"{retired_rel!r}",
                )
        for delta in plan.prospective_file_deltas:
            _verify_file_matches_blob(
                authority.implementation_root,
                delta.path,
                delta.before,
                code="retained_python.delta_before_mismatch",
            )
            after_bytes = _resolve_delta_after_bytes(
                delta, delta_blobs=delta_blobs, delta_blobs_dir=delta_blobs_dir
            )
            resolved_deltas.append((delta, after_bytes))
    else:
        for retired_rel in plan.prospective_retired_paths:
            retired_real = _require_safe_relative_path(
                authority.implementation_root,
                retired_rel,
                code="retained_python.retired_source_still_present",
            )
            if retired_real.exists() or retired_real.is_symlink():
                _fail(
                    "retained_python.retired_source_still_present",
                    "retired source path is still present in authored "
                    f"implementation: {retired_rel!r}",
                )
        for delta in plan.prospective_file_deltas:
            _verify_file_matches_blob(
                authority.implementation_root,
                delta.path,
                delta.after,
                code="retained_python.delta_after_mismatch",
            )
        verify_consumer_no_shadowing(authority.implementation_root, authority)

    with tempfile.TemporaryDirectory(prefix="litai-retained-python-") as tmpdir:
        workspace_root = Path(tmpdir).resolve()
        execution_root = workspace_root / "implementation"
        copy_retained_source_tree(
            authority.implementation_root,
            execution_root,
            authority.source_scope,
            allowed_missing_paths=(
                frozenset()
                if prospective
                else frozenset(plan.prospective_retired_paths)
            ),
        )
        effective_inventory = authority.harness_inventory
        if prospective and (
            plan.prospective_retired_paths or plan.prospective_file_deltas
        ):
            for retired_rel in plan.prospective_retired_paths:
                target = _require_safe_relative_path(
                    execution_root,
                    retired_rel,
                    code="retained_python.prospective_retired_invalid",
                )
                if target.exists():
                    target.unlink()
            for delta, after_bytes in resolved_deltas:
                target = _require_safe_relative_path(
                    execution_root,
                    delta.path,
                    code="retained_python.delta_path_invalid",
                )
                if after_bytes is None:
                    target.unlink(missing_ok=True)
                else:
                    _write_atomic_file(target, after_bytes)
            effective_inventory = _inventory_with_prospective_scope(
                authority.harness_inventory,
                retired_paths=plan.prospective_retired_paths,
                file_deltas=plan.prospective_file_deltas,
            )

        materialized = materialize_verified_python_providers(workspace_root, authority)
        verify_consumer_no_shadowing(execution_root, authority)
        launcher = build_isolated_python_launcher(
            workspace_root,
            execution_root=execution_root,
            materialized=materialized,
            interpreter=interpreter,
            runtime_environment=plan.runtime_environment,
        )
        import_origins = verify_sealed_python_import_origins(
            launcher, authority, materialized=materialized
        )
        try:
            report = execute_retained_harness(
                effective_inventory,
                legacy_root=execution_root,
                timeout_seconds=timeout_seconds,
                environment_overrides=launcher.environment_overrides,
                removed_environment_keys=launcher.removed_environment_keys,
            )
        except HarnessBaselineError as exc:
            raise RetainedPythonBridgeError(
                "retained_python.consumer_gate_failed",
                "consumer quality gate failed in sealed Python workspace: "
                f"{exc.message}",
            ) from exc
        materialized.require_unchanged()

    executed_stages, test_count = _extract_passed_test_count(report)
    if test_count < plan.minimum_test_count:
        _fail(
            "retained_python.insufficient_test_count",
            f"executed {test_count} passing tests, fewer than "
            f"minimum_test_count={plan.minimum_test_count}",
        )

    # Double-check consumer source tree and provider authority did not drift.
    real_tree_after = observe_retained_tree(
        authority.implementation_root, authority.source_scope
    )
    if real_tree_after != real_tree_before:
        _fail(
            "retained_python.consumer_source_mutated",
            "authored consumer implementation source changed during qualification",
        )
    rechecked = reopen_retained_python_bridge(
        project,
        binding_path=binding_path,
        workspace_plan_path=workspace_plan_path,
        qualification_archive_path=qualification_archive_path,
        https_base_url=https_base_url,
        https_token_env=https_token_env,
        offline=offline,
        wheel_target=wheel_target,
        dependency_authorities=dependency_authorities,
    )
    if rechecked.authority_identity != authority.authority_identity:
        _fail(
            "retained_python.custody_changed",
            "provider or binding authority changed during qualification",
        )

    receipt = RetainedPythonBridgeReceipt(
        importer_project_id=project.definition.project_id,
        binding_identity=authority.binding.identity,
        workspace_plan_identity=plan.identity,
        consumer_source_tree_identity=consumer_source_tree_id,
        provider_materialization_identity=materialized.materialization_identity,
        interpreter_observation_identity=interpreter.identity,
        import_origins=import_origins,
        executed_stages=executed_stages,
        test_count=test_count,
        prospective=prospective,
        source_retirement_identity=None if prospective else source_retirement_identity,
    )

    if receipt_output_path is not None:
        if path_is_link_or_reparse(receipt_output_path):
            _fail(
                "retained_python.receipt_path_unsafe",
                f"receipt output path cannot be a symlink: {receipt_output_path}",
            )
        _write_atomic_file(
            receipt_output_path, canonical_json_bytes(receipt.to_dict()) + b"\n"
        )
    return receipt


def _inventory_evidence_paths(inventory: dict[str, object]) -> set[str]:
    evidence: set[str] = set()
    commands = inventory.get("commands")
    if isinstance(commands, dict):
        for value in commands.values():
            if isinstance(value, dict) and isinstance(value.get("evidence"), str):
                evidence.add(value["evidence"])
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and isinstance(item.get("evidence"), str):
                        evidence.add(item["evidence"])
    return evidence


def retire_retained_python_source(
    project: LoadedProject,
    *,
    retirement_plan_path: Path,
    prospective_receipt_path: Path,
    acknowledge_source_retirement: bool,
    binding_path: Path | None = None,
    workspace_plan_path: Path | None = None,
    qualification_archive_path: Path | None = None,
    https_base_url: str | None = None,
    https_token_env: str | None = None,
    offline: bool | None = None,
    wheel_target: PythonWheelTarget | None = None,
    dependency_authorities: dict[
        str, tuple[StandardPythonBuildBinding, PythonSourceAuthority]
    ]
    | None = None,
    delta_blobs: Mapping[str, bytes] | None = None,
    delta_blobs_dir: Path | None = None,
    persist_binding_into_project: bool = False,
) -> dict[str, object]:
    """Separately acknowledged atomic source retirement with safe rollback."""

    if not acknowledge_source_retirement:
        _fail(
            "retained_python.retirement_not_acknowledged",
            "source retirement requires explicit --acknowledge-source-retirement",
        )

    authority = reopen_retained_python_bridge(
        project,
        binding_path=binding_path,
        workspace_plan_path=workspace_plan_path,
        qualification_archive_path=qualification_archive_path,
        https_base_url=https_base_url,
        https_token_env=https_token_env,
        offline=offline,
        wheel_target=wheel_target,
        dependency_authorities=dependency_authorities,
    )
    plan = authority.workspace_plan

    retirement_bytes = _read_regular_bytes(
        retirement_plan_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.retirement_plan_invalid",
    )
    try:
        retirement = RetainedPythonSourceRetirement.from_dict(
            _parse_strict_json_object(
                retirement_bytes, code="retained_python.retirement_plan_invalid"
            )
        )
    except (TypeError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.retirement_plan_invalid",
            f"invalid source retirement plan: {exc}",
        ) from exc

    receipt_bytes = _read_regular_bytes(
        prospective_receipt_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.prospective_receipt_invalid",
    )
    try:
        prospective_receipt = RetainedPythonBridgeReceipt.from_dict(
            _parse_strict_json_object(
                receipt_bytes, code="retained_python.prospective_receipt_invalid"
            )
        )
    except (TypeError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.prospective_receipt_invalid",
            f"invalid prospective receipt: {exc}",
        ) from exc

    if not prospective_receipt.prospective:
        _fail(
            "retained_python.prospective_receipt_required",
            "source retirement requires a prospective=true qualification receipt",
        )
    if (
        retirement.importer_project_id != project.definition.project_id
        or prospective_receipt.importer_project_id != project.definition.project_id
    ):
        _fail(
            "retained_python.importer_mismatch",
            "retirement plan or prospective receipt targets another project",
        )
    if prospective_receipt.identity != retirement.prospective_receipt_identity:
        _fail(
            "retained_python.prospective_receipt_mismatch",
            "prospective receipt identity differs from retirement plan",
        )
    if (
        retirement.binding_identity != authority.binding.identity
        or prospective_receipt.binding_identity != authority.binding.identity
    ):
        _fail(
            "retained_python.binding_drift",
            "binding drifted since prospective qualification",
        )
    if (
        retirement.workspace_plan_identity != plan.identity
        or prospective_receipt.workspace_plan_identity != plan.identity
    ):
        _fail(
            "retained_python.plan_drift",
            "workspace plan drifted since prospective qualification",
        )
    if (
        retirement.retired_paths != plan.prospective_retired_paths
        or retirement.file_deltas != plan.prospective_file_deltas
    ):
        _fail(
            "retained_python.retirement_scope_drift",
            "retirement plan paths or deltas differ from prospectively qualified plan",
        )

    real_tree = observe_retained_tree(
        authority.implementation_root, authority.source_scope
    )
    current_source_id = ContentIdentity.parse_uri(
        str(real_tree["source_tree"]["identity"])
    )
    if current_source_id != prospective_receipt.consumer_source_tree_identity:
        _fail(
            "retained_python.consumer_source_drift",
            "consumer implementation source drifted since prospective qualification",
        )

    # Shared-ownership protection: never retire harness evidence paths or .literate/.
    evidence_paths = _inventory_evidence_paths(authority.harness_inventory)
    for retired_rel in retirement.retired_paths:
        if retired_rel in evidence_paths:
            _fail(
                "retained_python.shared_ownership_conflict",
                f"refusing to retire harness inventory evidence path {retired_rel!r}",
            )
        if retired_rel == ".literate" or retired_rel.startswith(".literate/"):
            _fail(
                "retained_python.shared_ownership_conflict",
                f"refusing to retire framework metadata path {retired_rel!r}",
            )

    # Verify all pre-state files and load all delta target bytes BEFORE mutating.
    retired_backups: list[tuple[Path, bytes, tuple[int, ...], int]] = []
    for retired_rel in retirement.retired_paths:
        target = _require_safe_relative_path(
            authority.implementation_root,
            retired_rel,
            code="retained_python.retired_path_invalid",
        )
        content = _read_regular_bytes(
            target,
            max_bytes=_MAX_DELTA_FILE_BYTES,
            code="retained_python.retired_path_missing",
        )
        st = target.lstat()
        retired_backups.append(
            (target, content, _file_signature(target), stat.S_IMODE(st.st_mode))
        )

    delta_ops: list[
        tuple[Path, bytes | None, bytes | None, tuple[int, ...] | None, int]
    ] = []
    for delta in retirement.file_deltas:
        target = _verify_file_matches_blob(
            authority.implementation_root,
            delta.path,
            delta.before,
            code="retained_python.delta_before_mismatch",
        )
        before_bytes: bytes | None = None
        before_sig: tuple[int, ...] | None = None
        before_mode = 0o644
        if delta.before is not None:
            before_bytes = target.read_bytes()
            before_sig = _file_signature(target)
            before_mode = stat.S_IMODE(target.lstat().st_mode)
        after_bytes = _resolve_delta_after_bytes(
            delta, delta_blobs=delta_blobs, delta_blobs_dir=delta_blobs_dir
        )
        delta_ops.append((target, before_bytes, after_bytes, before_sig, before_mode))

    # Apply transactionally with foreign-file-preserving rollback.
    applied_unlinks: list[tuple[Path, bytes, int]] = []
    applied_writes: list[tuple[Path, bytes | None, tuple[int, ...] | None, int]] = []
    try:
        for target, orig_bytes, orig_sig, orig_mode in retired_backups:
            if _file_signature(target) != orig_sig:
                _fail(
                    "retained_python.concurrent_source_mutation",
                    f"file mutated concurrently before retirement: {target}",
                )
            target.unlink()
            applied_unlinks.append((target, orig_bytes, orig_mode))

        for target, before_bytes, after_bytes, before_sig, before_mode in delta_ops:
            if before_sig is not None and _file_signature(target) != before_sig:
                _fail(
                    "retained_python.concurrent_source_mutation",
                    f"file mutated concurrently before delta apply: {target}",
                )
            if after_bytes is None:
                target.unlink()
                applied_writes.append((target, before_bytes, None, before_mode))
            else:
                _write_atomic_file(target, after_bytes, mode=before_mode)
                applied_writes.append(
                    (target, before_bytes, _file_signature(target), before_mode)
                )

        if persist_binding_into_project:
            plan_dest = _require_safe_relative_path(
                project.root,
                authority.binding.workspace_plan_path,
                code="retained_python.plan_path_unsafe",
            )
            binding_rel = (
                project.context.framework_path(RETAINED_PYTHON_BRIDGE_FILE)
                .relative_to(project.root)
                .as_posix()
            )
            binding_dest = _require_safe_relative_path(
                project.root,
                binding_rel,
                code="retained_python.binding_path_unsafe",
            )
            _write_atomic_file(plan_dest, canonical_json_bytes(plan.to_dict()) + b"\n")
            _write_atomic_file(
                binding_dest, canonical_json_bytes(authority.binding.to_dict()) + b"\n"
            )
    except Exception:
        # Roll back ONLY unchanged owned mutations; preserve foreign/concurrent edits.
        for target, before_bytes, written_sig, before_mode in reversed(applied_writes):
            try:
                if written_sig is not None:
                    if not target.exists() or _file_signature(target) != written_sig:
                        continue
                elif target.exists() or target.is_symlink():
                    # A foreign file now occupies the deleted path: preserve it!
                    continue
                if before_bytes is None:
                    target.unlink(missing_ok=True)
                else:
                    _write_atomic_file(target, before_bytes, mode=before_mode)
            except OSError:
                continue
        for target, orig_bytes, orig_mode in reversed(applied_unlinks):
            try:
                if target.exists() or target.is_symlink():
                    # Foreign file created at retired path: preserve it!
                    continue
                _write_atomic_file(target, orig_bytes, mode=orig_mode)
            except OSError:
                continue
        raise

    return {
        "schema": "literate-ai/retained-python-retirement-result@1",
        "state": "retired",
        "importer_project_id": project.definition.project_id,
        "retirement_identity": retirement.identity.uri,
        "binding_identity": authority.binding.identity.uri,
        "workspace_plan_identity": plan.identity.uri,
        "retired_paths": list(retirement.retired_paths),
        "updated_paths": [item.path for item in retirement.file_deltas],
    }
