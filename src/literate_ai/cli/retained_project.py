"""Public retained-project planning, delegated to typed framework owners."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from literate_ai._filesystem import path_is_link_or_reparse, require_safe_directory
from literate_ai.adapters.retained_project_authoring import (
    RetainedProjectAuthoringCheckpoint,
    author_retained_project_inputs,
)
from literate_ai.adapters.retained_project_inputs import _stream
from literate_ai.adapters.retained_project_planning import (
    plan_retained_project_with_graph,
)
from literate_ai.adapters.standard_lifecycle_binding import (
    scoped_installed_framework_distribution_observations,
)
from literate_ai.contracts.identity import (
    ContentIdentity,
    HashAlgorithm,
    canonical_json_bytes,
)
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectManifest,
    RetainedProjectTreePolicy,
)
from literate_ai.contracts.retained_project_lifecycle import RetainedProjectProfile
from literate_ai.projects import ProjectError

from .errors import CliFailure
from .execution_workers import (
    admit_execution_worker_health,
    dispatch_with_worker_health_poll,
    select_execution_worker,
)


def retained_project_requested(args: Any) -> bool:
    """Keep explicit, even empty, retained selectors out of generated execution."""
    return (
        bool(getattr(args, "retained_project_plan", False))
        or bool(getattr(args, "retain_promotion_evidence", False))
    ) or any(
        getattr(args, key, None) is not None
        for key in (
            "retained_project",
            "retained_project_profile",
            "authorize_retained_project",
            "promotion_maximum_metadata_bytes",
            "promotion_maximum_memory_bytes",
            "promotion_maximum_document_bytes",
            "promotion_maximum_payload_bytes",
            "promotion_max_closure_steps",
            "promotion_timeout_seconds",
        )
    )


def human_retained_project_text(result: dict[str, Any], *, command: str) -> str:
    """Distinguish a read-only plan from live retained admission and publication."""
    admitted = result.get("admitted") is True
    status = "admitted" if admitted else "planned (read-only)"
    identity = result.get("plan_identity") or result.get("authorization_identity")
    lines = [f"Literate AI {command}: retained project {status}", f"Plan: {identity}"]
    if admitted:
        lines.append(f"Retained receipt: {result.get('retained_receipt_identity')}")
        lines.append(f"Custody: {result.get('custody_root')}")
        lines.append("Package and release qualification remain separate.")
    else:
        lines.append("Review and authorize this exact plan before execution.")
    return "\n".join(lines) + "\n"


def _unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Retained authority contains duplicate JSON keys")
        result[key] = value
    return result


def _document(path: Path, *, maximum_bytes=64 * 1024**2) -> tuple[bytes, object]:
    if path.absolute() != path.resolve(strict=True) or path_is_link_or_reparse(path):
        raise ValueError("Retained authority may not use redirected paths")
    if type(maximum_bytes) is not int or not 1 <= maximum_bytes <= 64 * 1024**2:
        raise ValueError("Retained authority requires a bounded document read")
    buffer = io.BytesIO()
    _stream(path.parent, path.name, maximum_bytes, output=buffer)
    content = buffer.getvalue()
    return content, json.loads(content, object_pairs_hook=_unique_object)


def author_retained_inputs_from_args(args: Any) -> dict[str, Any]:
    roots = {}
    for path, role in args.root:
        if not path or not role.strip() or path in roots:
            raise ValueError("Retained roots require unique paths and nonempty roles")
        roots[path] = role
    source = Path(args.source).absolute()
    output = Path(args.output).absolute()
    require_safe_directory(output.parent)
    if output.parent != output.parent.resolve(strict=True):
        raise ValueError("Retained authoring output parent is redirected")
    if output.exists() or output.is_symlink():
        raise ValueError("Retained authoring requires a new checkpoint path")
    if any(output.is_relative_to(source / path) for path in roots):
        raise ValueError(
            "Retained authoring output must be outside the selected inputs"
        )

    if (args.prior is None) != (args.expected_prior_identity is None):
        raise ValueError(
            "Retained authoring requires both prior checkpoint and identity"
        )
    prior = identity = None
    if args.prior is not None:
        identity = ContentIdentity.parse_uri(args.expected_prior_identity)
        _, document = _document(Path(args.prior).absolute())
        prior = RetainedProjectAuthoringCheckpoint.from_dict(document)

    result = author_retained_project_inputs(
        source,
        roots,
        RetainedProjectLimits(
            args.max_entries, args.max_file_bytes, args.max_total_bytes
        ),
        allow_internal_symlinks=args.allow_internal_symlinks,
        tree_policy=(
            None
            if args.tree_policy is None
            else RetainedProjectTreePolicy(
                case_sensitive=args.tree_policy == "case-sensitive"
            )
        ),
        executable_paths=tuple(sorted(args.executable)),
        prior=prior,
        expected_prior_identity=identity,
    )
    checkpoint = result.checkpoint
    data = canonical_json_bytes(checkpoint.to_dict())
    if len(data) > 64 * 1024**2:
        raise ValueError("Retained authoring checkpoint exceeds the document bound")
    response = {
        "checkpoint": str(output),
        "checkpoint_identity": ContentIdentity(
            HashAlgorithm.SHA256, hashlib.sha256(data).hexdigest()
        ).uri,
        "manifest_identity": checkpoint.manifest.identity.uri,
        "reused_files": result.reused_files,
        "stream_observations": result.stream_observations,
    }
    descriptor, staging = tempfile.mkstemp(
        prefix=".retained-authoring-", dir=output.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staging, output, follow_symlinks=False)
    finally:
        Path(staging).unlink()
    return response


def current_retained_project_authority(project: Any, binding: Any, args: Any):
    """Return the existing read-only re-planner shared by retained front doors."""
    if not args.retained_project_profile:
        raise ValueError("Retained-project mode requires an explicit locked profile")
    if (
        getattr(args, "retained_source", None)
        or getattr(args, "from_accepted_source", False)
        or args.force_regeneration
        or getattr(args, "update_receipt", False)
    ):
        raise ValueError(
            "Retained authority cannot replace existing source/receipt modes"
        )
    overrides = [
        "--" + key.replace("_", "-")
        for key in ("flavor", "model", "jobs", "source_cache_entry")
        if getattr(args, key, None) is not None
        and (key in {"model", "jobs"} or getattr(args, key))
    ]
    if overrides:
        raise ValueError(
            "Retained-project execution uses its locked profile; unsupported "
            "overrides: " + ", ".join(overrides)
        )
    if args.specification != ".":
        raise ValueError("Retained-project admission requires the complete project")
    return _current_authority_factory(project, binding, args)


def _current_authority_factory(project: Any, binding: Any, args: Any):
    """Re-plan from the manifest/profile files; shared with receipt promotion."""
    profile_path = project.root / args.retained_project_profile

    def current_authority():
        _manifest_bytes, manifest_data = _document(project.root / args.retained_project)
        profile_bytes, profile_data = _document(profile_path)
        manifest = RetainedProjectManifest.from_dict(manifest_data)
        profile = RetainedProjectProfile.from_dict(profile_data)
        worker = select_execution_worker(
            args, project_root=project.root, target_profile=args.target
        )
        planning = plan_retained_project_with_graph(
            project,
            binding,
            manifest,
            profile,
            worker_identity=worker.worker.identity,
            target=args.target,
            profile_path=profile_path,
            profile_bytes=profile_bytes,
        )
        return manifest, worker, planning

    return current_authority


def _promotion_read_policy(args):
    """Optional tighter caller limits preserve the original canonical ceilings."""
    from literate_ai.adapters.retained_promotion_evidence import HistoricalReadPolicy

    fields = {
        "maximum_metadata_bytes": "max_provider_metadata_bytes",
        "maximum_memory_bytes": "max_provider_memory_bytes",
        "maximum_document_bytes": "maximum_document_bytes",
        "maximum_payload_bytes": "maximum_payload_bytes",
        "max_closure_steps": "max_closure_steps",
        "timeout_seconds": "timeout_seconds",
    }
    return HistoricalReadPolicy(
        **{
            target: value
            for name, target in fields.items()
            if (value := getattr(args, "promotion_" + name, None)) is not None
        }
    )


def retained_project_from_args(
    project: Any, binding: Any, args: Any, *, consume_admission=None
) -> dict[str, object]:
    if getattr(args, "retained_project_plan", False):
        from literate_ai.adapters.readonly_authority import strict_readonly_authority

        with strict_readonly_authority():
            return _retained_project_from_args(
                project, binding, args, consume_admission=consume_admission
            )
    return _retained_project_from_args(
        project, binding, args, consume_admission=consume_admission
    )


def _retained_project_from_args(
    project: Any, binding: Any, args: Any, *, consume_admission=None
) -> dict[str, object]:
    with scoped_installed_framework_distribution_observations():
        return _retained_project_from_args_in_scope(
            project, binding, args, consume_admission=consume_admission
        )


def _retained_project_from_args_in_scope(
    project: Any, binding: Any, args: Any, *, consume_admission=None
) -> dict[str, object]:
    from literate_ai.adapters.project_validation import ProjectValidationError

    try:
        current_authority = current_retained_project_authority(project, binding, args)
        manifest, worker, planning = current_authority()
        plan = planning.plan
        if args.retained_project_plan:
            result = {"authority_mode": "retained-project", **planning.to_dict()}
            # A read-only diagnostic outside the frozen plan wire body lets an
            # operator review the runner pin before authorizing a costly run.
            # Generic plans without a complete policy keep their prior result.
            configured = project.definition.test_receipt_policy
            if (
                configured is not None
                and plan.profile.test_policy_identity is not None
                and any(member.role == "test-policy" for member in manifest.members)
            ):
                from literate_ai.adapters.retained_project_runner import (
                    RETAINED_PROJECT_RUNNER_SCHEMA,
                    retained_project_runner_identity,
                )
                from literate_ai.adapters.retained_project_testing import (
                    read_retained_project_test_policy,
                )

                policy = read_retained_project_test_policy(
                    project.root,
                    manifest,
                    plan.profile,
                    configured,
                )
                result["test_runner_identity"] = retained_project_runner_identity(
                    plan,
                    manifest,
                    policy,
                ).uri
                result["test_runner_schema"] = RETAINED_PROJECT_RUNNER_SCHEMA
            return result
        plan.require_authorization(args.authorize_retained_project)
        from literate_ai.adapters.component_lock_application import (
            current_project_component_locks,
        )
        from literate_ai.adapters.retained_project_runtime import (
            execute_local_retained_project,
        )
        from literate_ai.cache_directories import (
            CacheDirectoryError,
            select_cache_directories,
        )
        from literate_ai.storage.cas import StorageError

        health = admit_execution_worker_health(args, worker, plan.identity)
        try:
            directories = select_cache_directories(
                project.root,
                build_dir=getattr(args, "build_dir", None),
                obj_dir=getattr(args, "obj_dir", None),
            )
            (admission, workspace), polls = dispatch_with_worker_health_poll(
                args,
                worker,
                plan.identity,
                lambda: execute_local_retained_project(
                    project.root,
                    manifest,
                    planning,
                    component_locks=current_project_component_locks(project),
                    worker=worker.worker,
                    current_plan=lambda: current_authority()[2].plan,
                    test_receipt_policy=project.definition.test_receipt_policy,
                    cache_directories=directories,
                    authorization=args.authorize_retained_project,
                    allow_host_execution=args.allow_host_execution,
                    operator_environment=dict(os.environ),
                    sdk_project=project,
                    sdk_binding=binding,
                    **(
                        {"consume_admission": consume_admission}
                        if consume_admission is not None
                        else {}
                    ),
                    capture_promotion_evidence=getattr(
                        args, "retain_promotion_evidence", False
                    ),
                    promotion_evidence_policy=_promotion_read_policy(args)
                    if getattr(args, "retain_promotion_evidence", False)
                    else None,
                ),
            )
        except (
            ValueError,
            TypeError,
            OSError,
            CacheDirectoryError,
            StorageError,
        ) as exc:
            raise CliFailure("retained_project.execution_failed", str(exc)) from exc
        return {
            "authority_mode": "retained-project",
            "plan_identity": plan.identity.uri,
            "admitted": True,
            "retained_receipt": admission.receipt.to_dict(),
            "retained_receipt_identity": admission.receipt.identity.uri,
            "promotion_evidence": (
                admission.promotion_evidence_reference.to_dict()
                if hasattr(admission, "promotion_evidence_reference")
                else None
            ),
            "custody_root": str(admission.store.root),
            "workspace": str(workspace.root),
            "source_authority": "original",
            "release_authority": "original-source",
            "conversion_advanced": False,
            "package_qualified": False,
            "release_authorized": False,
            "worker_health": health,
            "worker_health_polls": list(polls),
        }
    except CliFailure:
        raise
    except ProjectValidationError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except (ValueError, TypeError, OSError) as exc:
        raise CliFailure("retained_project.admission_invalid", str(exc)) from exc


def promote_retained_receipt_from_args(project: Any, binding: Any, args: Any) -> dict:
    """Keep direct callers under the same strict public read-only authority scope."""
    from literate_ai.adapters.readonly_authority import strict_readonly_authority

    with strict_readonly_authority():
        return _promote_retained_receipt_from_args(project, binding, args)


def _promote_retained_receipt_from_args(project: Any, binding: Any, args: Any) -> dict:
    """Verify one admitted retained run and write its finalized receipt candidate."""
    from literate_ai.adapters.component_lock_application import (
        current_project_component_locks,
    )
    from literate_ai.adapters.retained_receipt_promotion import (
        RetainedReceiptPromotionError,
        promote_retained_run,
        promoted_project_revision,
        verify_retained_run,
    )
    from literate_ai.contracts.identity import ContentIdentity
    from literate_ai.storage.cas import FileSystemCAS, StorageError
    from literate_ai.test_receipts import (
        validate_project_test_receipt_finalized_value,
        write_project_test_receipt_finalized_candidate,
    )

    policy = project.definition.test_receipt_policy
    if policy is None or project.definition.test_receipt is None:
        raise CliFailure(
            "project.test_receipt_policy_unconfigured",
            "the project must configure test_receipt and test_receipt_policy",
        )
    try:
        if not args.retained_project or not args.retained_project_profile:
            raise ValueError(
                "--retained-project and --retained-project-profile are required"
            )
        current_authority = _current_authority_factory(project, binding, args)
        _manifest, worker, planning = current_authority()
        if worker.worker.is_remote:
            raise ValueError("retained.promotion.authenticated-remote-ingress-required")
        locks = current_project_component_locks(project)
        lock_ids = tuple(sorted((lock.identity for lock in locks), key=lambda i: i.uri))
        from literate_ai.adapters.project_validation import (
            validated_project_authority_identity as adapter_identity,
        )
        from literate_ai.adapters.retained_sdk_authority import (
            current_retained_sdk_snapshots,
        )

        revision = promoted_project_revision(
            adapter_identity(project.root, synchronize_source_intelligence=False),
            lock_ids,
        )
        authority_snapshot = (
            revision,
            lock_ids,
            planning.plan.identity,
            _manifest.identity,
            policy.identity,
        )

        def require_complete_current():
            current_manifest, current_worker, current_planning = current_authority()
            current_locks = current_project_component_locks(project)
            current_ids = tuple(
                sorted((lock.identity for lock in current_locks), key=lambda i: i.uri)
            )
            from literate_ai.projects import ProjectConfigurationStore

            current_definition = (
                ProjectConfigurationStore(project.root).read().definition
            )
            if current_definition.test_receipt_policy is None:
                raise ValueError("retained.promotion.current-policy-missing")
            observed = (
                promoted_project_revision(
                    adapter_identity(
                        project.root, synchronize_source_intelligence=False
                    ),
                    current_ids,
                ),
                current_ids,
                current_planning.plan.identity,
                current_manifest.identity,
                current_definition.test_receipt_policy.identity,
            )
            if observed != authority_snapshot or current_worker != worker:
                raise ValueError("retained.promotion.current-authority-changed")
            binding.require_unchanged()

        require_complete_current()
        store = FileSystemCAS(Path(args.custody_root), create=False)
        verified = verify_retained_run(
            store,
            ContentIdentity.parse_uri(args.retained_receipt),
            source=project.root,
            manifest=_manifest,
            planning=planning,
            component_locks=locks,
            test_receipt_policy=policy,
            promotion_evidence_identity=ContentIdentity.parse_uri(
                args.promotion_evidence
            ),
            require_current=binding.require_unchanged,
            read_policy=_promotion_read_policy(args),
            current_sdk_snapshots=(
                current_retained_sdk_snapshots(project, locks)
                if any(member.role == "sdk-policy" for member in _manifest.members)
                else ()
            ),
            expected_plan_identity=(
                ContentIdentity.parse_uri(args.plan) if args.plan else None
            ),
        )
        runner = verified.runner_identity.uri
        candidate = promote_retained_run(
            verified,
            project_id=project.definition.project_id,
            project_revision_identity=revision,
            component_lock_identities=lock_ids,
            receipt_policy=policy,
        )
        validate_project_test_receipt_finalized_value(
            project,
            candidate,
            project_revision_identity=adapter_identity(
                project.root, synchronize_source_intelligence=False
            ),
        )
        require_complete_current()
        if not args.dry_run:
            write_project_test_receipt_finalized_candidate(
                Path(args.candidate),
                candidate,
                require_current=require_complete_current,
                external_project_root=project.root,
            )
    except CliFailure:
        raise
    except RetainedReceiptPromotionError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except (ValueError, TypeError, OSError, StorageError) as exc:
        raise CliFailure("retained_promotion.invalid", str(exc)) from exc
    return {
        "schema": "literate-ai/retained-project-promotion@1",
        "written": not args.dry_run,
        "candidate": None if args.dry_run else str(args.candidate),
        "candidate_identity": candidate.identity.uri,
        "receipt_identity": candidate.receipt_identity.uri,
        "retained_receipt_identity": verified.receipt.identity.uri,
        "plan_identity": verified.plan.identity.uri,
        "runner_identity": runner,
        "tests_passed": verified.passed,
        "cache_evidence_provenance": {
            "source-cache-decision": "not-applicable-original-source-authority",
            "source-cache-lifecycle": "not-applicable-original-source-authority",
        },
        "next": "litai project test-receipt update CANDIDATE --project .",
    }
