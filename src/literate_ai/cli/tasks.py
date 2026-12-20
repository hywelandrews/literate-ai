"""CLI adapter for roadmap-backed project task management (ADR 0083)."""

from __future__ import annotations

import argparse
import getpass
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from literate_ai.contracts.project_tasks import (
    TaskActor,
    TaskActorKind,
    TaskCheckpoint,
    TaskRunningJob,
    TaskRunningJobStatus,
    TaskSourceReference,
    format_utc_timestamp,
)

from .errors import CliFailure

if TYPE_CHECKING:
    from literate_ai.ports.tasks import ExternalIssueRecord


def _actor_from_args(args: Any) -> TaskActor:
    actor_id = getattr(args, "actor", None) or getpass.getuser() or "local-actor"
    raw_kind = getattr(args, "actor_kind", "agent")
    try:
        kind = TaskActorKind(raw_kind)
    except ValueError as exc:
        raise CliFailure(
            "task.actor_kind_invalid",
            f"invalid actor kind: {raw_kind!r}; expected human or agent",
        ) from exc
    display_name = getattr(args, "actor_name", None)
    writer_identity = getattr(args, "external_handle", None)
    return TaskActor(
        actor_id=actor_id,
        actor_kind=kind,
        display_name=display_name,
        writer_identity=writer_identity,
    )


def _parse_rollover_args(values: list[str]) -> dict[str, str]:
    resolutions: dict[str, str] = {}
    for entry in values:
        work_id, sep, disposition = entry.partition("=")
        if not sep or not work_id.strip() or not disposition.strip():
            raise CliFailure(
                "task.rollover_argument_invalid",
                f"invalid --rollover value {entry!r}; "
                "expected WORK_ID=demote|repromote|complete",
            )
        resolutions[work_id.strip()] = disposition.strip()
    return resolutions


def _parse_running_jobs(values: list[str]) -> tuple[TaskRunningJob, ...]:
    jobs: list[TaskRunningJob] = []
    for entry in values:
        parts = entry.split(":")
        if len(parts) < 2 or not parts[0].strip():
            raise CliFailure(
                "task.running_job_invalid",
                f"invalid --running-job value {entry!r}; "
                "expected JOB_ID:STATUS[:BACKEND]",
            )
        job_id = parts[0].strip()
        try:
            status = TaskRunningJobStatus(parts[1].strip())
        except ValueError as exc:
            raise CliFailure(
                "task.running_job_status_invalid",
                f"invalid running job status {parts[1]!r}",
            ) from exc
        status_command = (
            parts[2].strip()
            if len(parts) > 2 and parts[2].strip()
            else f"inspect {job_id}"
        )
        jobs.append(
            TaskRunningJob(
                job_id=job_id,
                status_command=status_command,
                observed_status=status,
            )
        )
    return tuple(jobs)


def _load_issues_from_file(path: Path) -> tuple[ExternalIssueRecord, ...]:
    from literate_ai.ports.tasks import ExternalIssueRecord

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "task.intake_file_invalid",
            f"cannot read issue intake JSON from {path}: {exc}",
        ) from exc
    entries = payload.get("issues") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise CliFailure(
            "task.intake_file_invalid",
            "issue intake JSON must be a list of issue objects or {'issues': [...]}",
        )
    issues: list[ExternalIssueRecord] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise CliFailure(
                "task.intake_file_invalid",
                "each issue intake entry must be a JSON object",
            )
        raw_ref = entry.get("source_reference")
        if isinstance(raw_ref, dict):
            ref = TaskSourceReference.from_dict(raw_ref)
        else:
            ref = TaskSourceReference(
                provider=str(entry["provider"]),
                repository=str(entry["repository"]),
                issue_id=str(entry["issue_id"]),
                url=entry.get("url") or entry.get("issue_url"),
                observed_revision=entry.get("observed_revision"),
                source_milestone=entry.get("source_milestone"),
                source_assignees=tuple(entry.get("source_assignees") or ()),
            )
        issues.append(
            ExternalIssueRecord(
                source_reference=ref,
                title=str(entry["title"]),
                description=str(entry.get("description") or ""),
                state=str(entry.get("state") or "open"),
                created_at=entry.get("created_at"),
                updated_at=entry.get("updated_at"),
            )
        )
    return tuple(issues)


def register_task_parser(
    commands: argparse._SubParsersAction[Any],
    *,
    parser_class: type[argparse.ArgumentParser],
) -> None:
    """Register the ``litai task`` subcommand tree."""

    task = commands.add_parser(
        "task",
        help="roadmap-backed task queue, claim, checkpoint, and recovery commands",
    )
    task_commands = task.add_subparsers(
        dest="task_command", required=True, parser_class=parser_class
    )

    def _add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--project", default=".", help="project path (default: .)")
        sub.add_argument(
            "--now",
            default=None,
            help="explicit UTC ISO-8601 clock override for deterministic checks",
        )

    def _add_actor(sub: argparse.ArgumentParser, *, required: bool = False) -> None:
        sub.add_argument(
            "--actor",
            required=required,
            default=None,
            help="stable actor identifier (human, agent, or operator)",
        )
        sub.add_argument(
            "--actor-kind",
            choices=("human", "agent"),
            default="agent",
            help="actor kind (default: agent)",
        )
        sub.add_argument("--actor-name", default=None, help="optional display name")
        sub.add_argument(
            "--external-handle",
            default=None,
            help="optional forge handle for visible assignment sync",
        )

    queue_cmd = task_commands.add_parser(
        "queue",
        help="show caller in-progress tasks first, then ready unclaimed tasks",
    )
    _add_common(queue_cmd)
    queue_cmd.add_argument("--actor", default=None, help="caller actor identifier")

    backlog_cmd = task_commands.add_parser(
        "backlog", help="list roadmap backlog and demoted items"
    )
    _add_common(backlog_cmd)

    in_progress_cmd = task_commands.add_parser(
        "in-progress", help="list currently claimed active tasks"
    )
    _add_common(in_progress_cmd)
    in_progress_cmd.add_argument(
        "--actor", default=None, help="filter to a specific owner actor ID"
    )

    stale_cmd = task_commands.add_parser(
        "stale",
        help="list active tasks with 24h warning, 72h reclaim, or uncertain clock",
    )
    _add_common(stale_cmd)

    show_cmd = task_commands.add_parser(
        "show", help="inspect one task, its roadmap anchor, checkpoint, and history"
    )
    show_cmd.add_argument("work_id")
    _add_common(show_cmd)

    validate_cmd = task_commands.add_parser(
        "validate",
        help="fail-closed validate roadmap anchors, acyclicity, and task ledger state",
    )
    _add_common(validate_cmd)

    milestone_cmd = task_commands.add_parser(
        "milestone", help="inspect or configure the explicit current project milestone"
    )
    milestone_commands = milestone_cmd.add_subparsers(
        dest="milestone_command", required=True, parser_class=parser_class
    )
    milestone_show = milestone_commands.add_parser("show")
    _add_common(milestone_show)

    milestone_set = milestone_commands.add_parser("set")
    milestone_set.add_argument("milestone_id")
    milestone_set.add_argument(
        "--rollover",
        action="append",
        default=[],
        help="explicit rollover WORK_ID=demote|repromote|complete (repeatable)",
    )
    _add_actor(milestone_set)
    _add_common(milestone_set)

    intake_cmd = task_commands.add_parser(
        "intake",
        help="import external issues into roadmap backlog without activating them",
    )
    intake_cmd.add_argument(
        "--from-file",
        type=Path,
        default=None,
        help="JSON file containing external issues to import",
    )
    intake_cmd.add_argument(
        "--from-tracker",
        action="store_true",
        help="read open issues from the detected GitHub/GitLab tracker via gh/glab",
    )
    _add_actor(intake_cmd)
    _add_common(intake_cmd)

    promote_cmd = task_commands.add_parser(
        "promote",
        help="promote a roadmap item into the current milestone as unclaimed",
    )
    promote_cmd.add_argument("work_id")
    promote_cmd.add_argument(
        "--sync-provider",
        action="store_true",
        help="sync the promoted milestone to the detected tracker when supported",
    )
    promote_cmd.add_argument(
        "--reactivate",
        action="store_true",
        help="allow promoting a previously closed roadmap item",
    )
    _add_actor(promote_cmd)
    _add_common(promote_cmd)

    claim_cmd = task_commands.add_parser(
        "claim",
        help="claim an unclaimed current-milestone task with read-back verification",
    )
    claim_cmd.add_argument("work_id")
    claim_cmd.add_argument("--observed-generation", type=int, default=None)
    claim_cmd.add_argument("--observed-claim-generation", type=int, default=None)
    claim_cmd.add_argument("--external-task-binding", default=None)
    claim_cmd.add_argument(
        "--use-tracker",
        action="store_true",
        help="coordinate claim via GitHub/GitLab issue comments with read-back",
    )
    _add_actor(claim_cmd)
    _add_common(claim_cmd)

    verify_cmd = task_commands.add_parser(
        "verify-claim",
        help="verify actor, claim token, generation, claim_generation, and milestone",
    )
    verify_cmd.add_argument("work_id")
    verify_cmd.add_argument("--actor", required=True)
    verify_cmd.add_argument("--claim-token", required=True)
    verify_cmd.add_argument("--expected-milestone", default=None)
    verify_cmd.add_argument("--expected-generation", type=int, default=None)
    verify_cmd.add_argument("--expected-claim-generation", type=int, default=None)
    _add_common(verify_cmd)

    checkpoint_cmd = task_commands.add_parser(
        "checkpoint",
        help="record a progress, blocker, or heartbeat checkpoint for a task",
    )
    checkpoint_cmd.add_argument("work_id")
    checkpoint_cmd.add_argument("--claim-token", required=True)
    checkpoint_cmd.add_argument("--last-action", required=True)
    checkpoint_cmd.add_argument("--result", required=True)
    checkpoint_cmd.add_argument("--next-action", required=True)
    checkpoint_cmd.add_argument("--checkpoint-id", default=None)
    checkpoint_cmd.add_argument(
        "--cosmetic",
        action="store_true",
        help="mark as cosmetic/heartbeat update (does not reset 72h clock)",
    )
    checkpoint_cmd.add_argument("--blocker", action="append", default=[])
    checkpoint_cmd.add_argument(
        "--running-job",
        action="append",
        default=[],
        help="JOB_ID:STATUS[:BACKEND] (repeatable)",
    )
    checkpoint_cmd.add_argument("--artifact-ref", action="append", default=[])
    checkpoint_cmd.add_argument("--external-task-binding", default=None)
    checkpoint_cmd.add_argument("--use-tracker", action="store_true")
    _add_actor(checkpoint_cmd, required=True)
    _add_common(checkpoint_cmd)

    release_cmd = task_commands.add_parser(
        "release",
        help="release an active claim and fence the old claim token",
    )
    release_cmd.add_argument("work_id")
    release_cmd.add_argument("--claim-token", required=True)
    release_cmd.add_argument("--reason", default="voluntarily released by owner")
    release_cmd.add_argument("--use-tracker", action="store_true")
    _add_actor(release_cmd, required=True)
    _add_common(release_cmd)

    reclaim_cmd = task_commands.add_parser(
        "reclaim",
        help="reclaim a claimed task eligible after >= 72h without meaningful action",
    )
    reclaim_cmd.add_argument("work_id")
    reclaim_cmd.add_argument("--observed-generation", type=int, required=True)
    reclaim_cmd.add_argument("--observed-claim-generation", type=int, required=True)
    reclaim_cmd.add_argument("--observed-last-meaningful-action-at", default=None)
    reclaim_cmd.add_argument(
        "--inspected-live-jobs",
        action="store_true",
        help="confirm authoritative live-job inspection before reclaiming",
    )
    reclaim_cmd.add_argument(
        "--reason", default="reclaimed after >= 72h without meaningful action"
    )
    reclaim_cmd.add_argument("--use-tracker", action="store_true")
    _add_actor(reclaim_cmd, required=True)
    _add_common(reclaim_cmd)

    complete_cmd = task_commands.add_parser(
        "complete",
        help="complete a claimed task with verified roadmap checklist and evidence",
    )
    complete_cmd.add_argument("work_id")
    complete_cmd.add_argument("--claim-token", required=True)
    complete_cmd.add_argument(
        "--evidence",
        action="append",
        required=True,
        help="evidence reference (repeatable; at least one required)",
    )
    complete_cmd.add_argument("--use-tracker", action="store_true")
    _add_actor(complete_cmd, required=True)
    _add_common(complete_cmd)


def task_from_args(args: Any) -> tuple[dict[str, object], int]:
    """Execute one ``litai task`` subcommand and return a versioned JSON payload."""

    from literate_ai.adapters.project_tasks import (
        ProjectTaskService,
        create_tracker_task_adapter,
    )
    from literate_ai.application.project_tasks import TaskError

    project_path = Path(args.project)
    use_tracker = bool(
        getattr(args, "use_tracker", False)
        or getattr(args, "from_tracker", False)
        or getattr(args, "sync_provider", False)
    )
    adapter = create_tracker_task_adapter(project_path) if use_tracker else None
    try:
        service = ProjectTaskService.for_project(project_path, adapter=adapter)
        sub = args.task_command
        if sub == "queue":
            view = service.queue(actor_id=args.actor, now=args.now)
            return view.to_dict(), 0
        if sub == "backlog":
            items = service.list_backlog(now=args.now)
            return {
                "schema": "literate-ai/task-list@1",
                "view": "backlog",
                "project_identity": service.context.project_identity,
                "count": len(items),
                "tasks": [item.to_dict() for item in items],
            }, 0
        if sub == "in-progress":
            items = service.list_in_progress(actor_id=args.actor, now=args.now)
            return {
                "schema": "literate-ai/task-list@1",
                "view": "in_progress",
                "project_identity": service.context.project_identity,
                "count": len(items),
                "tasks": [item.to_dict() for item in items],
            }, 0
        if sub == "stale":
            items = service.list_stale(now=args.now)
            return {
                "schema": "literate-ai/task-list@1",
                "view": "stale",
                "project_identity": service.context.project_identity,
                "count": len(items),
                "tasks": [item.to_dict() for item in items],
            }, 0
        if sub == "show":
            record = service.show_task(args.work_id, now=args.now)
            return record.to_dict(), 0
        if sub == "validate":
            records = service.validate(now=args.now)
            return {
                "schema": "literate-ai/task-validation@1",
                "status": "ok",
                "project_identity": service.context.project_identity,
                "roadmap_path": service.context.roadmap_relative_path,
                "task_count": len(records),
                "tasks": [records[key].to_dict() for key in sorted(records)],
            }, 0
        if sub == "milestone":
            if args.milestone_command == "show":
                return service.get_milestone(), 0
            actor = _actor_from_args(args)
            rollover = _parse_rollover_args(list(args.rollover))
            return (
                service.set_milestone(
                    args.milestone_id,
                    actor=actor,
                    rollover_resolutions=rollover,
                    now=args.now,
                ),
                0,
            )
        if sub == "intake":
            actor = _actor_from_args(args)
            if args.from_file is not None:
                issues = _load_issues_from_file(args.from_file)
                return service.import_issues(issues, actor=actor, now=args.now), 0
            if args.from_tracker:
                if adapter is None:
                    raise CliFailure(
                        "task.tracker_unavailable",
                        "no GitHub or GitLab tracker resolved from Git remotes",
                    )
                return service.import_issues(None, actor=actor, now=args.now), 0
            raise CliFailure(
                "task.intake_source_required",
                "specify either --from-file PATH or --from-tracker",
            )
        if sub == "promote":
            actor = _actor_from_args(args)
            record = service.promote(
                args.work_id,
                actor=actor,
                sync_provider=bool(args.sync_provider),
                reactivate=bool(args.reactivate),
                now=args.now,
            )
            return record.to_dict(), 0
        if sub == "claim":
            actor = _actor_from_args(args)
            record = service.claim(
                args.work_id,
                actor=actor,
                observed_generation=args.observed_generation,
                observed_claim_generation=args.observed_claim_generation,
                external_task_binding=args.external_task_binding,
                now=args.now,
            )
            return record.to_dict(), 0
        if sub == "verify-claim":
            record = service.verify_claim(
                args.work_id,
                actor_id=args.actor,
                claim_token=args.claim_token,
                expected_milestone=args.expected_milestone,
                expected_generation=args.expected_generation,
                expected_claim_generation=args.expected_claim_generation,
                now=args.now,
            )
            return {
                "schema": "literate-ai/task-claim-verification@1",
                "verified": True,
                "task": record.to_dict(),
            }, 0
        if sub == "checkpoint":
            actor = _actor_from_args(args)
            recorded_at = args.now or format_utc_timestamp(
                datetime.now(UTC).replace(microsecond=0)
            )
            checkpoint = TaskCheckpoint(
                checkpoint_id=args.checkpoint_id or f"chk-{uuid.uuid4().hex[:12]}",
                recorded_at=recorded_at,
                meaningful_action=not bool(args.cosmetic),
                last_completed_action=args.last_action,
                current_result=args.result,
                next_safe_action=args.next_action,
                blockers=tuple(args.blocker),
                running_jobs=_parse_running_jobs(list(args.running_job)),
                retained_artifacts=tuple(args.artifact_ref),
                external_task_binding=args.external_task_binding,
            )
            record = service.checkpoint(
                args.work_id,
                actor=actor,
                claim_token=args.claim_token,
                checkpoint=checkpoint,
                now=recorded_at,
            )
            return record.to_dict(), 0
        if sub == "release":
            actor = _actor_from_args(args)
            record = service.release(
                args.work_id,
                actor=actor,
                claim_token=args.claim_token,
                reason=args.reason,
                now=args.now,
            )
            return record.to_dict(), 0
        if sub == "reclaim":
            actor = _actor_from_args(args)
            record = service.reclaim(
                args.work_id,
                actor=actor,
                observed_generation=args.observed_generation,
                observed_claim_generation=args.observed_claim_generation,
                observed_last_meaningful_action_at=args.observed_last_meaningful_action_at,
                inspected_live_jobs=bool(args.inspected_live_jobs),
                reason=args.reason,
                now=args.now,
            )
            return record.to_dict(), 0
        if sub == "complete":
            actor = _actor_from_args(args)
            record = service.complete(
                args.work_id,
                actor=actor,
                claim_token=args.claim_token,
                evidence_refs=tuple(args.evidence),
                now=args.now,
            )
            return record.to_dict(), 0
        raise CliFailure("task.command_unknown", f"unknown task command: {sub}")
    except (TaskError, ValueError) as exc:
        raise CliFailure(
            getattr(exc, "code", "task.failed"),
            getattr(exc, "message", str(exc)),
        ) from exc


__all__ = ["register_task_parser", "task_from_args"]
