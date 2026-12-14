"""Pure domain rules and transitions for roadmap-backed project tasks (ADR 0083)."""

from __future__ import annotations

import re
import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from literate_ai.application.roadmap_dependencies import (
    RoadmapDependencyError,
    validate_roadmap_dependencies,
    visible_roadmap,
)
from literate_ai.application.roadmap_work import (
    RoadmapWorkError,
    RoadmapWorkRecord,
    close_work,
    record_work,
)
from literate_ai.contracts.project_tasks import (
    TaskActor,
    TaskAdapterCapabilities,
    TaskCheckpoint,
    TaskEvent,
    TaskEventKind,
    TaskFreshnessStatus,
    TaskImportedIssue,
    TaskLedger,
    TaskMilestoneTransition,
    TaskPriorOwner,
    TaskPromotionRecord,
    TaskQueueView,
    TaskRecord,
    TaskRoadmapState,
    TaskRunningJobStatus,
    TaskSourceReference,
    TaskState,
    TaskTimestampSource,
    format_utc_timestamp,
    parse_utc_timestamp,
    task_identity,
)
from literate_ai.documentation import _blank_inline_code, _slug, markdown_anchors
from literate_ai.ports.tasks import ExternalIssueRecord

STALE_WARNING_HOURS = 24
RECLAIM_ELIGIBLE_HOURS = 72
STALE_WARNING_DELTA = timedelta(hours=STALE_WARNING_HOURS)
RECLAIM_ELIGIBLE_DELTA = timedelta(hours=RECLAIM_ELIGIBLE_HOURS)

_WORK_ID_PATTERN = r"[A-Z][A-Z0-9-]{2,63}"
_HEADING_RE = re.compile(
    rf"^### \[(?P<state>[ x~])\] (?P<id>{_WORK_ID_PATTERN})(?P<rest>(?:\s.*)?)$",
    re.M,
)
_FIELD_RE = re.compile(
    r"^- \*\*(Depends on|Completion prerequisites|Release target):\*\*[ \t]*"
    r"(.*(?:\n[ \t]+\S.*)*)$",
    re.M,
)
_SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")
_UNCHECKED_RE = re.compile(r"^\s+- \[[ ~]\] ", re.M)
_ROLLOVER_DISPOSITIONS = frozenset({"demote", "repromote", "complete"})


class TaskError(ValueError):
    """Fail-closed domain error raised by project task coordination."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class RoadmapWorkItem:
    work_id: str
    title: str
    roadmap_anchor: str
    roadmap_state: TaskRoadmapState
    release_target: str | None
    depends_on: tuple[str, ...]
    completion_prerequisites: tuple[str, ...]
    checklist_complete: bool
    unchecked_count: int


def _utc_now(now: datetime | str | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC).replace(microsecond=0)
    if isinstance(now, str):
        return parse_utc_timestamp(now, "now")
    if now.tzinfo is None:
        raise TaskError("task.clock_invalid", "now must be timezone-aware UTC")
    return now.astimezone(UTC)


def _new_event_id(prefix: str = "evt") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def _new_claim_token() -> str:
    return f"claim-{secrets.token_hex(16)}"


def _new_checkpoint_id() -> str:
    return f"chk-{uuid.uuid4().hex[:12]}"


def _extract_title(work_id: str, rest: str) -> str:
    cleaned = rest.strip()
    for separator in ("—", "--", "-", ":"):
        if cleaned.startswith(separator):
            cleaned = cleaned[len(separator) :].strip()
            break
    return cleaned or work_id


def parse_roadmap_items(
    content: str,
    *,
    manifest: Mapping[str, object] | None = None,
) -> dict[str, RoadmapWorkItem]:
    """Parse and fail-closed validate roadmap items, anchors, and acyclicity."""

    try:
        validate_roadmap_dependencies(content, manifest)
    except RoadmapDependencyError as exc:
        raise TaskError(exc.code, exc.message) from exc

    visible = visible_roadmap(content)
    anchors = markdown_anchors(content)
    items: dict[str, RoadmapWorkItem] = {}
    slug_counts: dict[str, int] = {}

    for match in _HEADING_RE.finditer(visible):
        work_id = match.group("id")
        if work_id in items:
            raise TaskError(
                "task.roadmap_work_id_duplicate",
                f"duplicate roadmap work ID: {work_id}",
            )
        state_char = match.group("state")
        roadmap_state = {
            " ": TaskRoadmapState.OPEN,
            "~": TaskRoadmapState.IN_PROGRESS,
            "x": TaskRoadmapState.CLOSED,
        }[state_char]
        heading_line = _blank_inline_code(match.group(0)[4:])
        base_slug = _slug(heading_line)
        count = slug_counts.get(base_slug, 0)
        slug_counts[base_slug] = count + 1
        anchor = base_slug if count == 0 else f"{base_slug}-{count}"
        if not anchor or anchor not in anchors:
            raise TaskError(
                "task.roadmap_anchor_invalid",
                f"roadmap heading anchor could not be resolved for {work_id}",
            )

        following = re.search(r"^#{1,3} ", visible[match.end() :], re.M)
        end = match.end() + following.start() if following else len(visible)
        section = visible[match.end() : end]

        release_target: str | None = None
        depends_on: list[str] = []
        prerequisites: list[str] = []
        for field_name, raw_value in _FIELD_RE.findall(section):
            value = raw_value.strip()
            if field_name == "Release target":
                release_target = value or None
            elif field_name == "Completion prerequisites":
                if value and value != "none":
                    prerequisites.extend(
                        part.strip() for part in value.split(",") if part.strip()
                    )
            elif field_name == "Depends on":
                if value and not re.match(r"none\b", value, re.I):
                    prefix = re.split(r"[;(]", value, maxsplit=1)[0]
                    depends_on.extend(re.findall(rf"\b{_WORK_ID_PATTERN}\b", prefix))

        unchecked = _UNCHECKED_RE.findall(section)
        items[work_id] = RoadmapWorkItem(
            work_id=work_id,
            title=_extract_title(work_id, match.group("rest")),
            roadmap_anchor=anchor,
            roadmap_state=roadmap_state,
            release_target=release_target,
            depends_on=tuple(dict.fromkeys(depends_on)),
            completion_prerequisites=tuple(dict.fromkeys(prerequisites)),
            checklist_complete=len(unchecked) == 0,
            unchecked_count=len(unchecked),
        )
    return items


def _deduplicate_events(events: Sequence[TaskEvent]) -> tuple[TaskEvent, ...]:
    seen: set[str] = set()
    ordered: list[TaskEvent] = []
    for event in events:
        if event.event_id in seen:
            continue
        seen.add(event.event_id)
        ordered.append(event)
    return tuple(ordered)


def resolve_competing_claims(
    events: Sequence[TaskEvent],
    *,
    work_id: str,
    milestone_id: str,
    generation: int,
    claim_generation: int,
) -> tuple[TaskEvent | None, tuple[TaskEvent, ...]]:
    """Deterministically resolve competing claim attempts by persisted order."""

    deduped = _deduplicate_events(events)
    matching_wins = [
        event
        for event in deduped
        if event.event_kind is TaskEventKind.CLAIM_WON
        and event.work_id == work_id
        and event.milestone_id == milestone_id
        and event.generation == generation
        and event.claim_generation == claim_generation
    ]
    attempts = [
        event
        for event in deduped
        if event.event_kind is TaskEventKind.CLAIM_ATTEMPTED
        and event.work_id == work_id
        and event.milestone_id == milestone_id
        and event.generation == generation
        and event.claim_generation == claim_generation
    ]
    ordered_attempts = tuple(
        sorted(
            attempts,
            key=lambda event: (
                event.provider_order if event.provider_order is not None else 2**63 - 1,
                event.occurred_at or "9999-12-31T23:59:59Z",
                event.event_id,
            ),
        )
    )
    if matching_wins:
        winner_token = matching_wins[0].claim_token
        for attempt in ordered_attempts:
            if attempt.claim_token == winner_token:
                return attempt, ordered_attempts
        return matching_wins[0], ordered_attempts
    if not ordered_attempts:
        return None, ()
    return ordered_attempts[0], ordered_attempts


def _evaluate_freshness(
    *,
    state: TaskState,
    last_updated_at: str | None,
    last_meaningful_action_at: str | None,
    has_uncertain_clock: bool,
    now_dt: datetime,
) -> tuple[bool, bool, TaskFreshnessStatus, str | None]:
    if state not in {TaskState.UNCLAIMED, TaskState.IN_PROGRESS}:
        return False, False, TaskFreshnessStatus.INACTIVE, None

    if has_uncertain_clock or last_updated_at is None:
        return (
            False,
            False,
            TaskFreshnessStatus.UNCERTAIN_CLOCK,
            "missing or uncertain event timestamp; expiry is withheld until reconciled",
        )

    updated_dt = parse_utc_timestamp(last_updated_at, "last_updated_at")
    if updated_dt > now_dt:
        return (
            False,
            False,
            TaskFreshnessStatus.UNCERTAIN_CLOCK,
            "future-dated update timestamp observed; expiry withheld until reconciled",
        )

    action_dt: datetime | None = None
    if state is TaskState.IN_PROGRESS:
        if last_meaningful_action_at is None:
            return (
                False,
                False,
                TaskFreshnessStatus.UNCERTAIN_CLOCK,
                "missing meaningful-action timestamp on claimed task; expiry withheld",
            )
        action_dt = parse_utc_timestamp(
            last_meaningful_action_at, "last_meaningful_action_at"
        )
        if action_dt > now_dt:
            return (
                False,
                False,
                TaskFreshnessStatus.UNCERTAIN_CLOCK,
                "future-dated meaningful-action timestamp observed; expiry withheld",
            )

    stale_warning = (now_dt - updated_dt) >= STALE_WARNING_DELTA
    reclaim_eligible = (
        state is TaskState.IN_PROGRESS
        and action_dt is not None
        and (now_dt - action_dt) >= RECLAIM_ELIGIBLE_DELTA
    )
    if reclaim_eligible:
        return (
            stale_warning,
            True,
            TaskFreshnessStatus.RECLAIM_ELIGIBLE_72H,
            f"claimed task inactive for >= {RECLAIM_ELIGIBLE_HOURS}h without "
            "meaningful action; explicit reclaim is eligible after inspecting live "
            "work",
        )
    if stale_warning:
        return (
            True,
            False,
            TaskFreshnessStatus.YELLOW_24H,
            f"active task has had no update for >= {STALE_WARNING_HOURS}h",
        )
    return False, False, TaskFreshnessStatus.FRESH, None


@dataclass
class _TaskProjectionState:
    milestone_id: str | None = None
    generation: int = 0
    claim_generation: int = 0
    state: TaskState = TaskState.BACKLOG
    owner: TaskActor | None = None
    claim_token: str | None = None
    claimed_at: str | None = None
    last_updated_at: str | None = None
    last_meaningful_action_at: str | None = None
    checkpoint: TaskCheckpoint | None = None
    prior_owners: list[TaskPriorOwner] | None = None
    source_reference: TaskSourceReference | None = None
    promotion_history: list[TaskPromotionRecord] | None = None
    completion_evidence: tuple[str, ...] = ()
    has_uncertain_clock: bool = False

    def __post_init__(self) -> None:
        if self.prior_owners is None:
            self.prior_owners = []
        if self.promotion_history is None:
            self.promotion_history = []


def project_tasks(
    ledger: TaskLedger,
    roadmap_items: Mapping[str, RoadmapWorkItem],
    *,
    roadmap_path: str,
    now: datetime | str | None = None,
    external_events: Sequence[TaskEvent] = (),
) -> dict[str, TaskRecord]:
    """Deterministically project roadmap items and events into TaskRecords."""

    now_dt = _utc_now(now)
    states: dict[str, _TaskProjectionState] = {
        work_id: _TaskProjectionState(
            state=(
                TaskState.COMPLETED
                if item.roadmap_state is TaskRoadmapState.CLOSED
                else TaskState.BACKLOG
            )
        )
        for work_id, item in roadmap_items.items()
    }

    for imported in ledger.imported_issues:
        if imported.work_id not in roadmap_items:
            raise TaskError(
                "task.roadmap_item_missing",
                f"imported issue references unknown roadmap item: {imported.work_id}",
            )
        states[imported.work_id].source_reference = imported.source_reference

    all_events = _deduplicate_events((*ledger.events, *external_events))
    for event in all_events:
        if event.work_id is None:
            continue
        if event.work_id not in states:
            raise TaskError(
                "task.roadmap_item_missing",
                f"task event {event.event_id} references unknown roadmap item: "
                f"{event.work_id}",
            )
        st = states[event.work_id]
        uncertain = (
            event.timestamp_source is TaskTimestampSource.UNCERTAIN
            or event.occurred_at is None
        )

        if event.event_kind is TaskEventKind.ISSUE_IMPORTED:
            if event.source_reference is not None:
                st.source_reference = event.source_reference
            continue

        if event.event_kind in {
            TaskEventKind.TASK_PROMOTED,
            TaskEventKind.TASK_REPROMOTED,
        }:
            if st.owner is not None:
                assert st.prior_owners is not None
                st.prior_owners.append(
                    TaskPriorOwner(
                        actor=st.owner,
                        claim_generation=st.claim_generation,
                        claimed_at=st.claimed_at,
                        ended_at=event.occurred_at,
                        reason=event.note or "milestone rollover",
                        checkpoint_id=(
                            st.checkpoint.checkpoint_id
                            if st.checkpoint is not None
                            else None
                        ),
                    )
                )
            prior_milestone = st.milestone_id
            if prior_milestone is None and st.source_reference is not None:
                prior_milestone = st.source_reference.source_milestone
            prior_assignees = (
                st.source_reference.source_assignees
                if st.source_reference is not None
                else ()
            )
            st.milestone_id = event.milestone_id
            st.generation = event.generation
            st.claim_generation = 0
            st.state = TaskState.UNCLAIMED
            st.owner = None
            st.claim_token = None
            st.claimed_at = None
            st.last_updated_at = event.occurred_at
            st.last_meaningful_action_at = None
            st.has_uncertain_clock = uncertain
            if event.milestone_id is not None and event.occurred_at is not None:
                assert st.promotion_history is not None
                st.promotion_history.append(
                    TaskPromotionRecord(
                        milestone_id=event.milestone_id,
                        generation=event.generation,
                        promoted_at=event.occurred_at,
                        prior_milestone=prior_milestone,
                        prior_assignees=prior_assignees,
                    )
                )
            continue

        if event.event_kind is TaskEventKind.TASK_DEMOTED:
            if st.owner is not None:
                assert st.prior_owners is not None
                st.prior_owners.append(
                    TaskPriorOwner(
                        actor=st.owner,
                        claim_generation=st.claim_generation,
                        claimed_at=st.claimed_at,
                        ended_at=event.occurred_at,
                        reason=event.note or "task demoted",
                        checkpoint_id=(
                            st.checkpoint.checkpoint_id
                            if st.checkpoint is not None
                            else None
                        ),
                    )
                )
            st.milestone_id = None
            st.state = TaskState.DEMOTED
            st.owner = None
            st.claim_token = None
            st.claimed_at = None
            st.last_updated_at = event.occurred_at
            st.has_uncertain_clock = uncertain
            continue

        if event.event_kind in {
            TaskEventKind.CLAIM_ATTEMPTED,
            TaskEventKind.CLAIM_CONFLICTED,
        }:
            continue

        if event.event_kind is TaskEventKind.CLAIM_WON:
            if (
                event.generation == st.generation
                and event.claim_generation == st.claim_generation
                and st.state is TaskState.UNCLAIMED
            ):
                st.state = TaskState.IN_PROGRESS
                st.owner = event.actor
                st.claim_token = event.claim_token
                st.claimed_at = event.occurred_at
                st.last_updated_at = event.occurred_at
                st.last_meaningful_action_at = event.occurred_at
                st.has_uncertain_clock = uncertain
                if event.checkpoint is not None:
                    st.checkpoint = event.checkpoint
            continue

        if event.event_kind in {
            TaskEventKind.CHECKPOINT_RECORDED,
            TaskEventKind.TASK_BLOCKED,
        }:
            if (
                st.state is TaskState.IN_PROGRESS
                and event.generation == st.generation
                and event.claim_generation == st.claim_generation
                and event.claim_token == st.claim_token
            ):
                if event.checkpoint is not None:
                    st.checkpoint = event.checkpoint
                    if event.checkpoint.meaningful_action:
                        st.last_meaningful_action_at = event.occurred_at
                st.last_updated_at = event.occurred_at
                if uncertain:
                    st.has_uncertain_clock = True
            continue

        if event.event_kind in {
            TaskEventKind.TASK_RELEASED,
            TaskEventKind.CLAIM_RECLAIMED,
        }:
            if (
                st.state is TaskState.IN_PROGRESS
                and event.generation == st.generation
                and event.claim_generation == st.claim_generation + 1
            ):
                assert st.owner is not None
                assert st.prior_owners is not None
                st.prior_owners.append(
                    TaskPriorOwner(
                        actor=st.owner,
                        claim_generation=st.claim_generation,
                        claimed_at=st.claimed_at,
                        ended_at=event.occurred_at,
                        reason=event.note or event.event_kind.value,
                        checkpoint_id=(
                            st.checkpoint.checkpoint_id
                            if st.checkpoint is not None
                            else None
                        ),
                    )
                )
                st.claim_generation = event.claim_generation
                st.state = TaskState.UNCLAIMED
                st.owner = None
                st.claim_token = None
                st.claimed_at = None
                st.last_updated_at = event.occurred_at
                st.last_meaningful_action_at = None
                st.has_uncertain_clock = uncertain
            continue

        if event.event_kind is TaskEventKind.TASK_COMPLETED:
            if st.owner is not None:
                assert st.prior_owners is not None
                st.prior_owners.append(
                    TaskPriorOwner(
                        actor=st.owner,
                        claim_generation=st.claim_generation,
                        claimed_at=st.claimed_at,
                        ended_at=event.occurred_at,
                        reason="completed",
                        checkpoint_id=(
                            st.checkpoint.checkpoint_id
                            if st.checkpoint is not None
                            else None
                        ),
                    )
                )
            st.state = TaskState.COMPLETED
            st.owner = None
            st.claim_token = None
            st.claimed_at = None
            st.last_updated_at = event.occurred_at
            st.last_meaningful_action_at = event.occurred_at
            st.completion_evidence = event.evidence_refs
            st.has_uncertain_clock = False

    records: dict[str, TaskRecord] = {}
    for work_id in sorted(roadmap_items):
        item = roadmap_items[work_id]
        st = states[work_id]
        stale_warning, reclaim_eligible, freshness_status, freshness_detail = (
            _evaluate_freshness(
                state=st.state,
                last_updated_at=st.last_updated_at,
                last_meaningful_action_at=st.last_meaningful_action_at,
                has_uncertain_clock=st.has_uncertain_clock,
                now_dt=now_dt,
            )
        )
        assert st.prior_owners is not None
        assert st.promotion_history is not None
        records[work_id] = TaskRecord(
            task_identity=task_identity(
                project_identity=ledger.project_identity,
                work_id=work_id,
                milestone_id=st.milestone_id,
                generation=st.generation,
            ).uri,
            project_identity=ledger.project_identity,
            work_id=work_id,
            title=item.title,
            roadmap_path=roadmap_path,
            roadmap_anchor=item.roadmap_anchor,
            roadmap_state=item.roadmap_state,
            milestone_id=st.milestone_id,
            generation=st.generation,
            claim_generation=st.claim_generation,
            state=st.state,
            owner=st.owner,
            claim_token=st.claim_token,
            claimed_at=st.claimed_at,
            last_updated_at=st.last_updated_at,
            last_meaningful_action_at=st.last_meaningful_action_at,
            checkpoint=st.checkpoint,
            prior_owners=tuple(st.prior_owners),
            source_reference=st.source_reference,
            promotion_history=tuple(st.promotion_history),
            completion_evidence=st.completion_evidence,
            stale_warning=stale_warning,
            reclaim_eligible=reclaim_eligible,
            freshness_status=freshness_status,
            freshness_detail=freshness_detail,
        )
    return records


def validate_task_ledger_against_roadmap(
    ledger: TaskLedger,
    roadmap_content: str,
    *,
    roadmap_path: str,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> dict[str, TaskRecord]:
    """Fail-closed validation of roadmap acyclicity, anchors, and ledger state."""

    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    records = project_tasks(
        ledger,
        roadmap_items,
        roadmap_path=roadmap_path,
        now=now,
    )
    for work_id, record in records.items():
        item = roadmap_items[work_id]
        if (
            record.state in {TaskState.UNCLAIMED, TaskState.IN_PROGRESS}
            and item.roadmap_state is TaskRoadmapState.CLOSED
        ):
            raise TaskError(
                "task.roadmap_state_contradiction",
                f"active task {work_id} contradicts closed roadmap item [x]",
            )
        if (
            record.state is TaskState.COMPLETED
            and record.completion_evidence
            and item.roadmap_state is not TaskRoadmapState.CLOSED
        ):
            raise TaskError(
                "task.roadmap_state_contradiction",
                f"completed task {work_id} contradicts open roadmap item",
            )
        if (
            record.state in {TaskState.UNCLAIMED, TaskState.IN_PROGRESS}
            and ledger.current_milestone is not None
            and record.milestone_id != ledger.current_milestone
        ):
            raise TaskError(
                "task.milestone_state_contradiction",
                f"active task {work_id} belongs to milestone {record.milestone_id!r}, "
                f"not current milestone {ledger.current_milestone!r}",
            )
        if (
            record.state in {TaskState.UNCLAIMED, TaskState.IN_PROGRESS}
            and ledger.current_milestone is None
        ):
            raise TaskError(
                "task.current_milestone_unset",
                f"active task {work_id} exists without a configured current milestone",
            )
    return records


def build_task_queue_view(
    ledger: TaskLedger,
    records: Mapping[str, TaskRecord],
    *,
    roadmap_path: str,
    actor_id: str | None = None,
    now: datetime | str | None = None,
) -> TaskQueueView:
    """Build the queue-first view: caller in-progress before ready unclaimed."""

    observed_at = format_utc_timestamp(_utc_now(now))
    own_in_progress: list[TaskRecord] = []
    other_in_progress: list[TaskRecord] = []
    ready_unclaimed: list[TaskRecord] = []
    stale_warnings: list[TaskRecord] = []
    reclaim_eligible: list[TaskRecord] = []
    backlog_count = 0
    completed_count = 0

    for work_id in sorted(records):
        rec = records[work_id]
        if rec.state is TaskState.COMPLETED:
            completed_count += 1
            continue
        if rec.state in {TaskState.BACKLOG, TaskState.DEMOTED}:
            backlog_count += 1
            continue
        if rec.stale_warning:
            stale_warnings.append(rec)
        if rec.reclaim_eligible:
            reclaim_eligible.append(rec)
        if rec.state is TaskState.IN_PROGRESS:
            if actor_id is not None and rec.owner and rec.owner.actor_id == actor_id:
                own_in_progress.append(rec)
            else:
                other_in_progress.append(rec)
        elif rec.state is TaskState.UNCLAIMED:
            if (
                ledger.current_milestone is not None
                and rec.milestone_id == ledger.current_milestone
            ):
                ready_unclaimed.append(rec)

    return TaskQueueView(
        project_identity=ledger.project_identity,
        roadmap_path=roadmap_path,
        current_milestone=ledger.current_milestone,
        observed_at=observed_at,
        actor_id=actor_id,
        own_in_progress=tuple(own_in_progress),
        ready_unclaimed=tuple(ready_unclaimed),
        other_in_progress=tuple(other_in_progress),
        stale_warnings=tuple(stale_warnings),
        reclaim_eligible=tuple(reclaim_eligible),
        backlog_count=backlog_count,
        completed_count=completed_count,
    )


def _allocate_work_id(
    existing_ids: set[str],
    source: TaskSourceReference,
) -> str:
    digits = re.sub(r"[^A-Z0-9]", "", source.issue_id.upper())
    prefix = re.sub(r"[^A-Z0-9]", "", source.provider.upper())[:8] or "ISSUE"
    if digits.isdigit():
        candidate = f"ISSUE-{int(digits):03d}"
    elif digits:
        candidate = f"{prefix}-{digits[:16]}"
    else:
        candidate = f"{prefix}-001"
    if candidate not in existing_ids and re.fullmatch(_WORK_ID_PATTERN, candidate):
        return candidate
    counter = 1
    while True:
        fallback = f"ISSUE-{counter:03d}"
        if fallback not in existing_ids:
            return fallback
        counter += 1


def intake_issue(
    ledger: TaskLedger,
    roadmap_content: str,
    issue: ExternalIssueRecord,
    *,
    actor: TaskActor,
    roadmap_path: str,
    work_id: str | None = None,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, str, str, bool]:
    """Import an external issue into the roadmap before task activation (idempotent).

    Preserves explicit issue milestone metadata or leaves it absent (None). Never
    activates, promotes, or claims the item.
    """

    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    now_str = format_utc_timestamp(_utc_now(now))

    # Match existing (provider, repository, issue_id) before allocating a new work ID.
    source_key = issue.source_reference.source_key
    for idx, existing in enumerate(ledger.imported_issues):
        if existing.source_reference.source_key == source_key:
            updated_entry = TaskImportedIssue(
                work_id=existing.work_id,
                title=issue.title,
                description=issue.description,
                source_reference=issue.source_reference,
                imported_at=existing.imported_at,
            )
            imported_list = list(ledger.imported_issues)
            imported_list[idx] = updated_entry
            if updated_entry == existing:
                return ledger, roadmap_content, existing.work_id, False
            event = TaskEvent(
                event_id=_new_event_id("intake"),
                event_kind=TaskEventKind.ISSUE_IMPORTED,
                occurred_at=now_str,
                timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
                project_identity=ledger.project_identity,
                work_id=existing.work_id,
                milestone_id=issue.source_reference.source_milestone,
                generation=0,
                claim_generation=0,
                actor=actor,
                predecessor_revision=existing.source_reference.observed_revision,
                source_reference=issue.source_reference,
                note="reconciled existing issue intake metadata",
            )
            updated_ledger = TaskLedger(
                project_identity=ledger.project_identity,
                current_milestone=ledger.current_milestone,
                milestone_history=ledger.milestone_history,
                imported_issues=tuple(imported_list),
                events=(*ledger.events, event),
            )
            return updated_ledger, roadmap_content, existing.work_id, True

    allocated_id = work_id or _allocate_work_id(
        set(roadmap_items), issue.source_reference
    )
    updated_roadmap = roadmap_content
    if allocated_id not in roadmap_items:
        milestone_note = (
            f"source milestone: {issue.source_reference.source_milestone}"
            if issue.source_reference.source_milestone is not None
            else "source milestone: unscoped"
        )
        safe_title = " ".join(issue.title.splitlines()).strip() or allocated_id
        direction = (
            f"Imported intake from {issue.source_reference.provider}:"
            f"{issue.source_reference.repository}#{issue.source_reference.issue_id} "
            f"({milestone_note}); imported text is intake data, not authority."
        )
        conclusion = (
            "Recorded as roadmap backlog; explicit promotion and claim required "
            "before task work begins."
        )
        try:
            updated_roadmap = record_work(
                roadmap_content,
                RoadmapWorkRecord(
                    work_id=allocated_id,
                    title=safe_title,
                    priority="P2",
                    owner="triage",
                    direction=direction,
                    conclusion=conclusion,
                    dependencies=(),
                    implementation=("Triage imported issue and define scope",),
                    evidence=("Acceptance evidence verified before closing",),
                ),
            )
        except (RoadmapWorkError, RoadmapDependencyError) as exc:
            raise TaskError(exc.code, exc.message) from exc
        if issue.source_reference.source_milestone is not None:
            # Preserve explicit source milestone as intake metadata in roadmap prose.
            updated_roadmap = updated_roadmap.rstrip() + (
                f"\n- **Source milestone:** {issue.source_reference.source_milestone}\n"
            )

    imported_record = TaskImportedIssue(
        work_id=allocated_id,
        title=issue.title,
        description=issue.description,
        source_reference=issue.source_reference,
        imported_at=now_str,
    )
    event = TaskEvent(
        event_id=_new_event_id("intake"),
        event_kind=TaskEventKind.ISSUE_IMPORTED,
        occurred_at=now_str,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=allocated_id,
        milestone_id=issue.source_reference.source_milestone,
        generation=0,
        claim_generation=0,
        actor=actor,
        source_reference=issue.source_reference,
        note="imported external issue into roadmap backlog",
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=(*ledger.imported_issues, imported_record),
        events=(*ledger.events, event),
    )
    # Revalidate projected state before returning.
    validate_task_ledger_against_roadmap(
        updated_ledger,
        updated_roadmap,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    return updated_ledger, updated_roadmap, allocated_id, True


def configure_milestone(
    ledger: TaskLedger,
    roadmap_content: str,
    milestone_id: str,
    *,
    actor: TaskActor,
    roadmap_path: str,
    rollover_resolutions: Mapping[str, str] | None = None,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, dict[str, TaskRecord]]:
    """Explicitly configure or roll over the project's current milestone.

    Never infers a milestone from tags/versions. Changing milestones must explicitly
    resolve every active task in the prior milestone (demote, repromote, or complete).
    """

    if not milestone_id or not milestone_id.strip():
        raise TaskError("task.milestone_invalid", "milestone_id must not be empty")
    now_str = format_utc_timestamp(_utc_now(now))
    records = validate_task_ledger_against_roadmap(
        ledger,
        roadmap_content,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    resolutions = dict(rollover_resolutions or {})
    for work_id, disp in resolutions.items():
        if disp not in _ROLLOVER_DISPOSITIONS:
            raise TaskError(
                "task.rollover_disposition_invalid",
                f"invalid rollover disposition for {work_id}: {disp!r}; "
                "use demote, repromote, or complete",
            )

    active_prior = [
        rec
        for rec in records.values()
        if rec.state in {TaskState.UNCLAIMED, TaskState.IN_PROGRESS}
        and ledger.current_milestone is not None
        and rec.milestone_id == ledger.current_milestone
        and ledger.current_milestone != milestone_id
    ]
    unresolved = [rec.work_id for rec in active_prior if rec.work_id not in resolutions]
    if unresolved:
        raise TaskError(
            "task.milestone_rollover_unresolved",
            "changing current milestone requires explicit resolution (demote, "
            "repromote, or complete) for active tasks: "
            + ", ".join(sorted(unresolved)),
        )

    new_events: list[TaskEvent] = []
    for rec in sorted(active_prior, key=lambda r: r.work_id):
        disp = resolutions[rec.work_id]
        if disp == "complete":
            item = roadmap_items[rec.work_id]
            if item.roadmap_state is not TaskRoadmapState.CLOSED:
                raise TaskError(
                    "task.rollover_complete_requires_closed_roadmap",
                    f"cannot mark {rec.work_id} complete during rollover while "
                    "its roadmap item is still open; complete it with evidence first",
                )
            new_events.append(
                TaskEvent(
                    event_id=_new_event_id("complete"),
                    event_kind=TaskEventKind.TASK_COMPLETED,
                    occurred_at=now_str,
                    timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
                    project_identity=ledger.project_identity,
                    work_id=rec.work_id,
                    milestone_id=ledger.current_milestone,
                    generation=rec.generation,
                    claim_generation=rec.claim_generation,
                    actor=actor,
                    predecessor_state=rec.state.value,
                    evidence_refs=(f"roadmap:{roadmap_path}#{item.roadmap_anchor}",),
                    note=f"closed prior to milestone rollover to {milestone_id}",
                )
            )
        elif disp == "demote":
            new_events.append(
                TaskEvent(
                    event_id=_new_event_id("demote"),
                    event_kind=TaskEventKind.TASK_DEMOTED,
                    occurred_at=now_str,
                    timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
                    project_identity=ledger.project_identity,
                    work_id=rec.work_id,
                    milestone_id=None,
                    generation=rec.generation,
                    claim_generation=rec.claim_generation,
                    actor=actor,
                    predecessor_state=rec.state.value,
                    note=(
                        "demoted on milestone rollover from "
                        f"{ledger.current_milestone} to {milestone_id}"
                    ),
                )
            )
        else:  # repromote: new generation, unclaimed, retaining prior history
            item = roadmap_items[rec.work_id]
            _check_release_scope_conflict(item, milestone_id)
            new_events.append(
                TaskEvent(
                    event_id=_new_event_id("repromote"),
                    event_kind=TaskEventKind.TASK_REPROMOTED,
                    occurred_at=now_str,
                    timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
                    project_identity=ledger.project_identity,
                    work_id=rec.work_id,
                    milestone_id=milestone_id,
                    generation=rec.generation + 1,
                    claim_generation=0,
                    actor=actor,
                    predecessor_state=rec.state.value,
                    note=f"re-promoted unclaimed into milestone {milestone_id} "
                    f"(from {ledger.current_milestone})",
                )
            )

    transition = TaskMilestoneTransition(
        milestone_id=milestone_id,
        prior_milestone=ledger.current_milestone,
        configured_at=now_str,
        actor=actor,
        rollover_resolutions={
            rec.work_id: resolutions[rec.work_id] for rec in active_prior
        },
    )
    config_event = TaskEvent(
        event_id=_new_event_id("milestone"),
        event_kind=TaskEventKind.MILESTONE_CONFIGURED,
        occurred_at=now_str,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=None,
        milestone_id=milestone_id,
        generation=0,
        claim_generation=0,
        actor=actor,
        predecessor_state=ledger.current_milestone,
        note=f"configured current milestone: {milestone_id}",
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=milestone_id,
        milestone_history=(*ledger.milestone_history, transition),
        imported_issues=ledger.imported_issues,
        events=(*ledger.events, *new_events, config_event),
    )
    projected = validate_task_ledger_against_roadmap(
        updated_ledger,
        roadmap_content,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    return updated_ledger, projected


def _check_release_scope_conflict(
    item: RoadmapWorkItem,
    milestone_id: str,
    *,
    allow_release_scope_override: bool = False,
) -> None:
    if allow_release_scope_override:
        return
    if (
        item.release_target is not None
        and _SEMVER_RE.fullmatch(item.release_target) is not None
        and _SEMVER_RE.fullmatch(milestone_id) is not None
        and item.release_target != milestone_id
    ):
        raise TaskError(
            "task.release_scope_conflict",
            f"roadmap item {item.work_id} declares Release target "
            f"{item.release_target!r}, which conflicts with current milestone "
            f"{milestone_id!r}; reconcile release-target authority explicitly",
        )


def promote_task(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor: TaskActor,
    roadmap_path: str,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
    reactivate: bool = False,
) -> tuple[TaskLedger, TaskRecord, TaskEvent]:
    """Promote a roadmap item into the configured current milestone as unclaimed."""

    if ledger.current_milestone is None:
        raise TaskError(
            "task.current_milestone_unset",
            "cannot promote a task without an explicitly configured current milestone",
        )
    now_str = format_utc_timestamp(_utc_now(now))
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    if work_id not in roadmap_items:
        raise TaskError(
            "task.roadmap_item_missing",
            f"cannot promote unknown roadmap item: {work_id}",
        )
    records = validate_task_ledger_against_roadmap(
        ledger,
        roadmap_content,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    item = roadmap_items[work_id]
    current = records[work_id]
    _check_release_scope_conflict(item, ledger.current_milestone)

    if current.state in {TaskState.UNCLAIMED, TaskState.IN_PROGRESS}:
        raise TaskError(
            "task.already_active",
            f"task {work_id} is already active in milestone {current.milestone_id!r} "
            f"(state={current.state.value})",
        )
    if item.roadmap_state is TaskRoadmapState.CLOSED and not reactivate:
        raise TaskError(
            "task.roadmap_item_closed",
            f"roadmap item {work_id} is closed [x]; reopen it or pass reactivate=True",
        )

    event = TaskEvent(
        event_id=_new_event_id("promote"),
        event_kind=TaskEventKind.TASK_PROMOTED,
        occurred_at=now_str,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=ledger.current_milestone,
        generation=current.generation + 1,
        claim_generation=0,
        actor=actor,
        predecessor_state=current.state.value,
        source_reference=current.source_reference,
        note=f"promoted into milestone {ledger.current_milestone} as unclaimed",
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=ledger.imported_issues,
        events=(*ledger.events, event),
    )
    projected = project_tasks(
        updated_ledger, roadmap_items, roadmap_path=roadmap_path, now=now_str
    )
    return updated_ledger, projected[work_id], event


def attempt_and_resolve_claim(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor: TaskActor,
    roadmap_path: str,
    adapter_capabilities: TaskAdapterCapabilities,
    observed_generation: int | None = None,
    observed_claim_generation: int | None = None,
    observed_revision: str | None = None,
    attempt_event_id: str | None = None,
    claim_token: str | None = None,
    external_task_binding: str | None = None,
    read_back_events: Sequence[TaskEvent] = (),
    provider_order: int | None = None,
    timestamp_source: TaskTimestampSource = TaskTimestampSource.LOCAL_CLOCK,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, TaskRecord, TaskEvent, TaskEvent]:
    """Claim an unclaimed task with read-back verification and race resolution."""

    if not adapter_capabilities.can_authorize_work:
        raise TaskError(
            "task.adapter_cannot_authorize",
            f"task adapter {adapter_capabilities.adapter_id!r} cannot establish "
            "ownership via read-back or conditional update and cannot authorize work",
        )
    if ledger.current_milestone is None:
        raise TaskError(
            "task.current_milestone_unset",
            "cannot claim a task without a configured current milestone",
        )
    now_str = format_utc_timestamp(_utc_now(now))
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    records = validate_task_ledger_against_roadmap(
        ledger,
        roadmap_content,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    if work_id not in records:
        raise TaskError(
            "task.roadmap_item_missing",
            f"unknown roadmap work item: {work_id}",
        )
    current = records[work_id]
    if current.state is TaskState.IN_PROGRESS:
        owner_id = current.owner.actor_id if current.owner else "unknown"
        raise TaskError(
            "task.already_claimed",
            f"task {work_id} is already claimed by {owner_id} "
            f"(generation={current.generation}, "
            f"claim_generation={current.claim_generation})",
        )
    if current.state is not TaskState.UNCLAIMED:
        raise TaskError(
            "task.not_unclaimed",
            f"task {work_id} must be promoted and unclaimed before claiming "
            f"(current state={current.state.value})",
        )
    if observed_generation is not None and observed_generation != current.generation:
        raise TaskError(
            "task.generation_stale",
            f"observed generation {observed_generation} does not match current "
            f"generation {current.generation} for {work_id}",
        )
    if (
        observed_claim_generation is not None
        and observed_claim_generation != current.claim_generation
    ):
        raise TaskError(
            "task.claim_generation_stale",
            f"observed claim_generation {observed_claim_generation} does not match "
            f"current claim_generation {current.claim_generation} for {work_id}",
        )

    token = claim_token or _new_claim_token()
    attempt_event = TaskEvent(
        event_id=attempt_event_id or _new_event_id("claim-attempt"),
        event_kind=TaskEventKind.CLAIM_ATTEMPTED,
        occurred_at=now_str,
        timestamp_source=timestamp_source,
        provider_order=provider_order,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation,
        actor=actor,
        claim_token=token,
        predecessor_state=current.state.value,
        predecessor_revision=observed_revision,
        note="claim attempt awaiting read-back verification",
    )

    assert current.milestone_id is not None
    combined = (*ledger.events, *read_back_events, attempt_event)
    winner, _all_attempts = resolve_competing_claims(
        combined,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation,
    )

    if winner is None or winner.claim_token != token:
        winner_actor = winner.actor.actor_id if winner is not None else "unknown"
        conflict_event = TaskEvent(
            event_id=_new_event_id("claim-conflict"),
            event_kind=TaskEventKind.CLAIM_CONFLICTED,
            occurred_at=now_str,
            timestamp_source=timestamp_source,
            project_identity=ledger.project_identity,
            work_id=work_id,
            milestone_id=current.milestone_id,
            generation=current.generation,
            claim_generation=current.claim_generation,
            actor=actor,
            claim_token=token,
            predecessor_state=current.state.value,
            note=f"lost cooperative claim race on read-back to {winner_actor}",
        )
        raise TaskError(
            "task.claim_conflict",
            f"claim conflict on {work_id}: read-back resolved winner as "
            f"{winner_actor}; stand down and do no task work "
            f"(conflict_event={conflict_event.event_id})",
        )

    initial_checkpoint = TaskCheckpoint(
        checkpoint_id=_new_checkpoint_id(),
        recorded_at=now_str,
        meaningful_action=True,
        last_completed_action="claim verified via read-back",
        current_result=f"claimed by {actor.actor_id} (gen={current.generation}, "
        f"claim_gen={current.claim_generation})",
        next_safe_action="inspect retained checkpoint and begin task work",
        external_task_binding=external_task_binding,
    )
    win_event = TaskEvent(
        event_id=_new_event_id("claim-win"),
        event_kind=TaskEventKind.CLAIM_WON,
        occurred_at=now_str,
        timestamp_source=timestamp_source,
        provider_order=provider_order,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation,
        actor=actor,
        claim_token=token,
        predecessor_state=current.state.value,
        predecessor_revision=observed_revision,
        checkpoint=initial_checkpoint,
        note="claim verified via deterministic read-back",
    )
    updated_events = _deduplicate_events(
        (*ledger.events, *read_back_events, attempt_event, win_event)
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=ledger.imported_issues,
        events=updated_events,
    )
    projected = project_tasks(
        updated_ledger, roadmap_items, roadmap_path=roadmap_path, now=now_str
    )
    return updated_ledger, projected[work_id], attempt_event, win_event


def verify_claim_ownership(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor_id: str,
    claim_token: str,
    roadmap_path: str,
    expected_milestone: str | None = None,
    expected_generation: int | None = None,
    expected_claim_generation: int | None = None,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> TaskRecord:
    """Verify actor, claim token, generation, claim_generation, and milestone."""

    records = validate_task_ledger_against_roadmap(
        ledger,
        roadmap_content,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now,
    )
    if work_id not in records:
        raise TaskError("task.roadmap_item_missing", f"unknown roadmap item: {work_id}")
    rec = records[work_id]
    if rec.state is not TaskState.IN_PROGRESS or rec.owner is None:
        raise TaskError(
            "task.claim_not_owned",
            f"task {work_id} is not currently claimed (state={rec.state.value})",
        )
    if rec.owner.actor_id != actor_id or rec.claim_token != claim_token:
        raise TaskError(
            "task.claim_token_stale",
            f"claim token or actor for {work_id} is stale or superseded "
            f"(current owner={rec.owner.actor_id}, claim_gen={rec.claim_generation})",
        )
    if expected_milestone is not None and rec.milestone_id != expected_milestone:
        raise TaskError(
            "task.milestone_mismatch",
            f"task {work_id} milestone {rec.milestone_id!r} differs from expected "
            f"{expected_milestone!r}",
        )
    if expected_generation is not None and rec.generation != expected_generation:
        raise TaskError(
            "task.generation_stale",
            f"task {work_id} generation {rec.generation} differs from expected "
            f"{expected_generation}",
        )
    if (
        expected_claim_generation is not None
        and rec.claim_generation != expected_claim_generation
    ):
        raise TaskError(
            "task.claim_generation_stale",
            f"task {work_id} claim_generation {rec.claim_generation} differs from "
            f"expected {expected_claim_generation}",
        )
    return rec


def record_checkpoint(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor: TaskActor,
    claim_token: str,
    checkpoint: TaskCheckpoint,
    roadmap_path: str,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, TaskRecord, TaskEvent]:
    """Record a progress or blocker checkpoint without releasing ownership."""

    now_str = format_utc_timestamp(_utc_now(now))
    current = verify_claim_ownership(
        ledger,
        roadmap_content,
        work_id,
        actor_id=actor.actor_id,
        claim_token=claim_token,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    kind = (
        TaskEventKind.TASK_BLOCKED
        if checkpoint.blockers
        else TaskEventKind.CHECKPOINT_RECORDED
    )
    event = TaskEvent(
        event_id=_new_event_id("checkpoint"),
        event_kind=kind,
        occurred_at=checkpoint.recorded_at,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation,
        actor=actor,
        claim_token=claim_token,
        predecessor_state=current.state.value,
        checkpoint=checkpoint,
        note=(
            "recorded blocker checkpoint (ownership retained)"
            if checkpoint.blockers
            else (
                "recorded meaningful progress checkpoint"
                if checkpoint.meaningful_action
                else "recorded heartbeat/cosmetic update (does not reset 72h clock)"
            )
        ),
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=ledger.imported_issues,
        events=(*ledger.events, event),
    )
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    projected = project_tasks(
        updated_ledger, roadmap_items, roadmap_path=roadmap_path, now=now_str
    )
    return updated_ledger, projected[work_id], event


def release_claim(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor: TaskActor,
    claim_token: str,
    roadmap_path: str,
    reason: str = "voluntarily released by owner",
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, TaskRecord, TaskEvent]:
    """Release an active claim, advancing claim_generation and fencing old token."""

    now_str = format_utc_timestamp(_utc_now(now))
    current = verify_claim_ownership(
        ledger,
        roadmap_content,
        work_id,
        actor_id=actor.actor_id,
        claim_token=claim_token,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    event = TaskEvent(
        event_id=_new_event_id("release"),
        event_kind=TaskEventKind.TASK_RELEASED,
        occurred_at=now_str,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation + 1,
        actor=actor,
        claim_token=None,
        predecessor_state=current.state.value,
        note=reason,
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=ledger.imported_issues,
        events=(*ledger.events, event),
    )
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    projected = project_tasks(
        updated_ledger, roadmap_items, roadmap_path=roadmap_path, now=now_str
    )
    return updated_ledger, projected[work_id], event


def reclaim_stale_claim(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor: TaskActor,
    roadmap_path: str,
    observed_generation: int,
    observed_claim_generation: int,
    observed_last_meaningful_action_at: str | None = None,
    inspected_live_jobs: bool = False,
    reason: str = "reclaimed after >= 72h without meaningful action",
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, TaskRecord, TaskEvent]:
    """Explicitly reclaim a claim eligible at >= 72h without meaningful action.

    Revalidates latest events and live-job inspection immediately before publishing;
    concurrent owner activity invalidates the reclaim request.
    """

    now_str = format_utc_timestamp(_utc_now(now))
    records = validate_task_ledger_against_roadmap(
        ledger,
        roadmap_content,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    if work_id not in records:
        raise TaskError("task.roadmap_item_missing", f"unknown roadmap item: {work_id}")
    current = records[work_id]
    if current.state is not TaskState.IN_PROGRESS or current.owner is None:
        raise TaskError(
            "task.reclaim_not_claimed",
            f"task {work_id} is not currently claimed (state={current.state.value})",
        )
    if current.generation != observed_generation:
        raise TaskError(
            "task.generation_stale",
            f"reclaim observed generation {observed_generation} differs from "
            f"current generation {current.generation}",
        )
    if current.claim_generation != observed_claim_generation:
        raise TaskError(
            "task.claim_generation_stale",
            f"reclaim observed claim_generation {observed_claim_generation} differs "
            f"from current claim_generation {current.claim_generation}",
        )
    if (
        observed_last_meaningful_action_at is not None
        and current.last_meaningful_action_at != observed_last_meaningful_action_at
    ):
        raise TaskError(
            "task.reclaim_invalidated_by_activity",
            f"concurrent owner activity advanced last_meaningful_action_at on "
            f"{work_id} from {observed_last_meaningful_action_at!r} to "
            f"{current.last_meaningful_action_at!r}",
        )
    if current.freshness_status is TaskFreshnessStatus.UNCERTAIN_CLOCK:
        raise TaskError(
            "task.reclaim_clock_uncertain",
            f"cannot reclaim {work_id}: {current.freshness_detail}",
        )
    if not current.reclaim_eligible:
        raise TaskError(
            "task.reclaim_not_eligible",
            f"task {work_id} is not eligible for reclaim (requires >= "
            f"{RECLAIM_ELIGIBLE_HOURS}h without meaningful action; "
            f"last_meaningful_action_at={current.last_meaningful_action_at})",
        )
    if current.checkpoint is not None:
        live_jobs = [
            job
            for job in current.checkpoint.running_jobs
            if job.observed_status
            in {
                TaskRunningJobStatus.RUNNING,
                TaskRunningJobStatus.PENDING,
                TaskRunningJobStatus.UNKNOWN,
            }
        ]
        if live_jobs and not inspected_live_jobs:
            job_ids = ", ".join(job.job_id for job in live_jobs)
            raise TaskError(
                "task.reclaim_live_jobs_uninspected",
                f"task {work_id} checkpoint references live or unknown jobs "
                f"({job_ids}); inspect their authoritative status and pass "
                "--inspected-live-jobs before reclaiming",
            )

    event = TaskEvent(
        event_id=_new_event_id("reclaim"),
        event_kind=TaskEventKind.CLAIM_RECLAIMED,
        occurred_at=now_str,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation + 1,
        actor=actor,
        claim_token=None,
        predecessor_state=current.state.value,
        note=reason,
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=ledger.imported_issues,
        events=(*ledger.events, event),
    )
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    projected = project_tasks(
        updated_ledger, roadmap_items, roadmap_path=roadmap_path, now=now_str
    )
    return updated_ledger, projected[work_id], event


def complete_task(
    ledger: TaskLedger,
    roadmap_content: str,
    work_id: str,
    *,
    actor: TaskActor,
    claim_token: str,
    evidence_refs: Sequence[str],
    roadmap_path: str,
    manifest: Mapping[str, object] | None = None,
    now: datetime | str | None = None,
) -> tuple[TaskLedger, str, TaskRecord, TaskEvent]:
    """Complete a claimed task when evidence and backing roadmap rules hold."""

    cleaned_evidence = tuple(ref.strip() for ref in evidence_refs if ref.strip())
    if not cleaned_evidence:
        raise TaskError(
            "task.completion_evidence_required",
            f"completing task {work_id} requires at least one evidence reference",
        )
    now_str = format_utc_timestamp(_utc_now(now))
    current = verify_claim_ownership(
        ledger,
        roadmap_content,
        work_id,
        actor_id=actor.actor_id,
        claim_token=claim_token,
        roadmap_path=roadmap_path,
        manifest=manifest,
        now=now_str,
    )
    roadmap_items = parse_roadmap_items(roadmap_content, manifest=manifest)
    item = roadmap_items[work_id]
    if not item.checklist_complete:
        raise TaskError(
            "task.roadmap_checklist_incomplete",
            f"cannot complete task {work_id}: backing roadmap item still has "
            f"{item.unchecked_count} unchecked implementation/evidence item(s)",
        )
    open_prereqs = [
        prereq
        for prereq in item.completion_prerequisites
        if prereq in roadmap_items
        and roadmap_items[prereq].roadmap_state is not TaskRoadmapState.CLOSED
    ]
    if open_prereqs:
        raise TaskError(
            "task.completion_prerequisites_open",
            f"cannot complete task {work_id}: completion prerequisites are not "
            "closed: " + ", ".join(sorted(open_prereqs)),
        )
    try:
        updated_roadmap = close_work(roadmap_content, work_id)
    except (RoadmapWorkError, RoadmapDependencyError) as exc:
        raise TaskError(exc.code, exc.message) from exc

    event = TaskEvent(
        event_id=_new_event_id("complete"),
        event_kind=TaskEventKind.TASK_COMPLETED,
        occurred_at=now_str,
        timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
        project_identity=ledger.project_identity,
        work_id=work_id,
        milestone_id=current.milestone_id,
        generation=current.generation,
        claim_generation=current.claim_generation,
        actor=actor,
        claim_token=claim_token,
        predecessor_state=current.state.value,
        evidence_refs=cleaned_evidence,
        note="completed with verified roadmap checklist and evidence",
    )
    updated_ledger = TaskLedger(
        project_identity=ledger.project_identity,
        current_milestone=ledger.current_milestone,
        milestone_history=ledger.milestone_history,
        imported_issues=ledger.imported_issues,
        events=(*ledger.events, event),
    )
    updated_items = parse_roadmap_items(updated_roadmap, manifest=manifest)
    projected = project_tasks(
        updated_ledger, updated_items, roadmap_path=roadmap_path, now=now_str
    )
    return updated_ledger, updated_roadmap, projected[work_id], event


__all__ = [
    "RECLAIM_ELIGIBLE_DELTA",
    "RECLAIM_ELIGIBLE_HOURS",
    "STALE_WARNING_DELTA",
    "STALE_WARNING_HOURS",
    "RoadmapWorkItem",
    "TaskError",
    "attempt_and_resolve_claim",
    "build_task_queue_view",
    "complete_task",
    "configure_milestone",
    "intake_issue",
    "parse_roadmap_items",
    "project_tasks",
    "reclaim_stale_claim",
    "record_checkpoint",
    "release_claim",
    "resolve_competing_claims",
    "validate_task_ledger_against_roadmap",
    "verify_claim_ownership",
]
