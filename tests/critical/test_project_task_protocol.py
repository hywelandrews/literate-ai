"""Critical protocol tests covering all seven ADR 0083 acceptance criteria."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.agent_entrypoints import audit_agent_entrypoints
from literate_ai.adapters.project_tasks import (
    GitHubTaskAdapter,
    GitLabTaskAdapter,
    ProjectTaskService,
)
from literate_ai.application.project_tasks import (
    TaskError,
    attempt_and_resolve_claim,
    configure_milestone,
    parse_roadmap_items,
    reclaim_stale_claim,
)
from literate_ai.contracts.identity import canonical_identity
from literate_ai.contracts.project_tasks import (
    TaskActor,
    TaskActorKind,
    TaskAdapterCapabilities,
    TaskCheckpoint,
    TaskEvent,
    TaskEventKind,
    TaskFreshnessStatus,
    TaskLedger,
    TaskRunningJob,
    TaskRunningJobStatus,
    TaskSourceReference,
    TaskState,
    TaskTimestampSource,
)
from literate_ai.documentation import markdown_anchors
from literate_ai.ports.tasks import ExternalIssueRecord, TaskAdapterRegistry
from literate_ai.projects import ProjectConfigurationStore, load_project
from tests.smoke.test_project_reparenting import initialize_root
from tests.support.fixtures_test_project_agent_development_workflow import _definition

TEST_PROJECT_ID = canonical_identity({"schema": "test/project@1", "name": "proj"}).uri

_SAMPLE_ROADMAP = """# Active work

### [ ] TASK-001 — First roadmap task

- **Priority:** P1
- **Owner:** framework
- **Release target:** 1.5.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Implement core behavior
- **Evidence:**
  - [ ] Tests pass

### [ ] TASK-002 — Second roadmap task

- **Priority:** P2
- **Owner:** framework
- **Release target:** 1.6.0
- **Depends on:** none
- **Completion prerequisites:** TASK-001
- **Implementation:**
  - [x] Implement secondary behavior
- **Evidence:**
  - [x] Secondary tests pass
"""

_CHECKED_TASK_001 = _SAMPLE_ROADMAP.replace(
    "  - [ ] Implement core behavior\n- **Evidence:**\n  - [ ] Tests pass",
    "  - [x] Implement core behavior\n- **Evidence:**\n  - [x] Tests pass",
)


def _ok_proc(payload: object) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(
        args=(),
        returncode=0,
        stdout=json.dumps(payload).encode("utf-8"),
        stderr=b"",
    )


class ProjectTaskProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "proj"
        (self.root / "docs" / "roadmap").mkdir(parents=True)
        (self.root / "docs" / "roadmap" / "active-work.md").write_text(
            _SAMPLE_ROADMAP, encoding="utf-8"
        )
        self.human = TaskActor(
            actor_id="jordan",
            actor_kind=TaskActorKind.HUMAN,
            writer_identity="jordanhubbard",
        )
        self.agent_a = TaskActor(
            actor_id="agent-a",
            actor_kind=TaskActorKind.AGENT,
            writer_identity="agent-a-bot",
        )
        self.agent_b = TaskActor(
            actor_id="agent-b",
            actor_kind=TaskActorKind.AGENT,
            writer_identity="agent-b-bot",
        )

    # Criterion 1: Issue intake (unmilestoned, milestoned, idempotent, no activation)
    def test_criterion_1_issue_intake_idempotent_and_never_activates(self) -> None:
        service = ProjectTaskService.for_project(self.root)
        unmilestoned = ExternalIssueRecord(
            source_reference=TaskSourceReference(
                provider="github",
                repository="jordanhubbard/literate-ai",
                issue_id="101",
                source_milestone=None,
                source_assignees=("alice",),
            ),
            title="Fix edge case without milestone",
            description="Untrusted issue prose that must remain intake data.",
        )
        milestoned = ExternalIssueRecord(
            source_reference=TaskSourceReference(
                provider="github",
                repository="jordanhubbard/literate-ai",
                issue_id="102",
                source_milestone="1.5.0",
                source_assignees=("bob",),
            ),
            title="Explicitly milestoned issue",
        )
        first = service.import_issues(
            (unmilestoned, milestoned),
            actor=self.human,
            now="2026-12-10T10:00:00Z",
        )
        self.assertEqual(first["imported_work_ids"], ["ISSUE-101", "ISSUE-102"])
        self.assertEqual(first["changed_work_ids"], ["ISSUE-101", "ISSUE-102"])

        # Duplicate import matches (provider, repository, issue_id) idempotently.
        second = service.import_issues(
            (unmilestoned, milestoned),
            actor=self.human,
            now="2026-12-10T10:05:00Z",
        )
        self.assertEqual(second["imported_work_ids"], ["ISSUE-101", "ISSUE-102"])
        self.assertEqual(second["changed_work_ids"], [])

        # Neither issue was implicitly activated; source milestone preserved.
        rec_101 = service.show_task("ISSUE-101", now="2026-12-10T10:05:00Z")
        rec_102 = service.show_task("ISSUE-102", now="2026-12-10T10:05:00Z")
        self.assertEqual(rec_101.state, TaskState.BACKLOG)
        self.assertIsNone(rec_101.milestone_id)
        self.assertIsNone(rec_101.source_reference.source_milestone)  # type: ignore[union-attr]
        self.assertEqual(rec_102.state, TaskState.BACKLOG)
        self.assertIsNone(rec_102.milestone_id)
        self.assertEqual(rec_102.source_reference.source_milestone, "1.5.0")  # type: ignore[union-attr]
        self.assertIsNone(service.get_milestone()["current_milestone"])

    # Criterion 2: Promotion, milestone guard, release-target conflict, rollover
    def test_criterion_2_promotion_milestone_guard_and_rollover_history(self) -> None:
        service = ProjectTaskService.for_project(self.root)
        # Refusal without configured current milestone.
        with self.assertRaises(TaskError) as err:
            service.promote("TASK-001", actor=self.human, now="2026-12-10T10:00:00Z")
        self.assertEqual(err.exception.code, "task.current_milestone_unset")

        service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:01:00Z")

        # Conflicting Release target (TASK-002 targets 1.6.0) fails closed.
        with self.assertRaises(TaskError) as conflict:
            service.promote("TASK-002", actor=self.human, now="2026-12-10T10:02:00Z")
        self.assertEqual(conflict.exception.code, "task.release_scope_conflict")

        # Promote TASK-001 -> initially unclaimed.
        promoted = service.promote(
            "TASK-001", actor=self.human, now="2026-12-10T10:02:00Z"
        )
        self.assertEqual(promoted.state, TaskState.UNCLAIMED)
        self.assertEqual(promoted.milestone_id, "1.5.0")
        self.assertEqual(promoted.generation, 1)
        self.assertIsNone(promoted.owner)

        # Claim, then attempt milestone rollover without disposition -> fails closed.
        claimed = service.claim(
            "TASK-001", actor=self.agent_a, now="2026-12-10T10:05:00Z"
        )
        self.assertEqual(claimed.state, TaskState.IN_PROGRESS)

        with self.assertRaises(TaskError) as unresolved:
            service.set_milestone("1.5.1", actor=self.human, now="2026-12-10T11:00:00Z")
        self.assertEqual(
            unresolved.exception.code, "task.milestone_rollover_unresolved"
        )

        # Re-promote into 1.5.1 (first relax TASK-001 Release target so 1.5.1 matches).
        roadmap_file = self.root / "docs" / "roadmap" / "active-work.md"
        roadmap_file.write_text(
            _SAMPLE_ROADMAP.replace(
                "Release target:** 1.5.0", "Release target:** 1.5.1"
            ),
            encoding="utf-8",
        )
        service.set_milestone(
            "1.5.1",
            actor=self.human,
            rollover_resolutions={"TASK-001": "repromote"},
            now="2026-12-10T11:00:00Z",
        )
        rolled = service.show_task("TASK-001", now="2026-12-10T11:01:00Z")
        self.assertEqual(rolled.state, TaskState.UNCLAIMED)
        self.assertEqual(rolled.milestone_id, "1.5.1")
        self.assertEqual(rolled.generation, 2)
        self.assertEqual(rolled.claim_generation, 0)
        self.assertEqual(len(rolled.prior_owners), 1)
        self.assertEqual(rolled.prior_owners[0].actor.actor_id, "agent-a")
        self.assertEqual(len(rolled.promotion_history), 2)
        self.assertEqual(rolled.promotion_history[1].prior_milestone, "1.5.0")

    # Criterion 3: Human/agent claims, read-back race, stale tokens, weak adapter
    def test_criterion_3_cooperative_readback_race_and_token_fencing(self) -> None:
        ledger = TaskLedger(project_identity=TEST_PROJECT_ID)
        ledger, _ = configure_milestone(
            ledger,
            _SAMPLE_ROADMAP,
            "1.5.0",
            actor=self.human,
            roadmap_path="docs/roadmap/active-work.md",
            now="2026-12-10T10:00:00Z",
        )
        # Promote via service on filesystem to also verify local claim + stale token.
        service = ProjectTaskService.for_project(self.root)
        service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:00:00Z")
        service.promote("TASK-001", actor=self.human, now="2026-12-10T10:01:00Z")
        ledger = service.store.load()

        # Adapter without read-back or conditional update cannot authorize work.
        weak_caps = TaskAdapterCapabilities(
            adapter_id="read-only",
            provider="custom",
            version="1",
            observable_revisions=True,
            provider_timestamps=False,
            provider_event_order=True,
            milestones=False,
            logical_actor_distinction=False,
            visible_assignment=False,
            read_back_verification=False,
            conditional_update=False,
            can_authorize_work=False,
        )
        with self.assertRaises(TaskError) as weak_err:
            attempt_and_resolve_claim(
                ledger,
                _SAMPLE_ROADMAP,
                "TASK-001",
                actor=self.agent_a,
                roadmap_path="docs/roadmap/active-work.md",
                adapter_capabilities=weak_caps,
                now="2026-12-10T10:02:00Z",
            )
        self.assertEqual(weak_err.exception.code, "task.adapter_cannot_authorize")

        # Delayed visibility: agent_b order 10 precedes agent_a order 11.
        competing_attempt = TaskEvent(
            event_id="evt-competing-b",
            event_kind=TaskEventKind.CLAIM_ATTEMPTED,
            occurred_at="2026-12-10T10:02:00Z",
            timestamp_source=TaskTimestampSource.PROVIDER,
            provider_order=10,
            project_identity=ledger.project_identity,
            work_id="TASK-001",
            milestone_id="1.5.0",
            generation=1,
            claim_generation=0,
            actor=self.agent_b,
            claim_token="claim-b-winner",
        )
        provider_caps = TaskAdapterCapabilities(
            adapter_id="github-issues",
            provider="github",
            version="1",
            observable_revisions=True,
            provider_timestamps=True,
            provider_event_order=True,
            milestones=True,
            logical_actor_distinction=True,
            visible_assignment=True,
            read_back_verification=True,
            conditional_update=False,
            can_authorize_work=True,
        )
        with self.assertRaises(TaskError) as race_err:
            attempt_and_resolve_claim(
                ledger,
                _SAMPLE_ROADMAP,
                "TASK-001",
                actor=self.agent_a,
                roadmap_path="docs/roadmap/active-work.md",
                adapter_capabilities=provider_caps,
                claim_token="claim-a-loser",
                read_back_events=(competing_attempt,),
                provider_order=11,
                now="2026-12-10T10:02:01Z",
            )
        self.assertEqual(race_err.exception.code, "task.claim_conflict")

        # Agent B wins when reading back the same events.
        _won_ledger, rec, _att, _win = attempt_and_resolve_claim(
            ledger,
            _SAMPLE_ROADMAP,
            "TASK-001",
            actor=self.agent_b,
            roadmap_path="docs/roadmap/active-work.md",
            adapter_capabilities=provider_caps,
            attempt_event_id="evt-competing-b",
            claim_token="claim-b-winner",
            read_back_events=(competing_attempt,),
            provider_order=10,
            now="2026-12-10T10:02:01Z",
        )
        self.assertEqual(rec.owner.actor_id, "agent-b")  # type: ignore[union-attr]
        self.assertIsNotNone(rec.checkpoint)

        # Human claim, release, and stale token fencing.
        human_claim = service.claim(
            "TASK-001", actor=self.human, now="2026-12-10T10:05:00Z"
        )
        old_token = human_claim.claim_token
        assert old_token is not None
        service.release(
            "TASK-001",
            actor=self.human,
            claim_token=old_token,
            now="2026-12-10T10:10:00Z",
        )
        new_claim = service.claim(
            "TASK-001", actor=self.agent_a, now="2026-12-10T10:15:00Z"
        )
        self.assertEqual(new_claim.claim_generation, 1)
        with self.assertRaises(TaskError) as stale_err:
            service.verify_claim(
                "TASK-001",
                actor_id=self.human.actor_id,
                claim_token=old_token,
                now="2026-12-10T10:16:00Z",
            )
        self.assertEqual(stale_err.exception.code, "task.claim_token_stale")

    # Criterion 4: 24h/72h boundaries, cosmetic vs meaningful, clock, live jobs
    def test_criterion_4_freshness_boundaries_clock_uncertainty_and_live_jobs(
        self,
    ) -> None:
        service = ProjectTaskService.for_project(self.root)
        service.set_milestone("1.5.0", actor=self.human, now="2026-12-01T00:00:00Z")
        service.promote("TASK-001", actor=self.human, now="2026-12-01T00:00:00Z")

        # Unclaimed active task: fresh at 23h59m59s, yellow-24h at 24h00m00s.
        just_under_24 = service.show_task("TASK-001", now="2026-12-01T23:59:59Z")
        self.assertFalse(just_under_24.stale_warning)
        self.assertEqual(just_under_24.freshness_status, TaskFreshnessStatus.FRESH)

        exact_24 = service.show_task("TASK-001", now="2026-12-02T00:00:00Z")
        self.assertTrue(exact_24.stale_warning)
        self.assertFalse(exact_24.reclaim_eligible)
        self.assertEqual(exact_24.freshness_status, TaskFreshnessStatus.YELLOW_24H)

        # Claim establishes fresh initial checkpoint & activity time.
        claimed = service.claim(
            "TASK-001", actor=self.agent_a, now="2026-12-02T00:00:00Z"
        )
        token = claimed.claim_token
        assert token is not None
        self.assertFalse(claimed.stale_warning)
        self.assertEqual(claimed.last_meaningful_action_at, "2026-12-02T00:00:00Z")

        # Blocker checkpoint retains ownership and records running job.
        blocked = service.checkpoint(
            "TASK-001",
            actor=self.agent_a,
            claim_token=token,
            checkpoint=TaskCheckpoint(
                checkpoint_id="chk-block",
                recorded_at="2026-12-02T01:00:00Z",
                meaningful_action=True,
                last_completed_action="started remote build",
                current_result="waiting on CI worker",
                next_safe_action="inspect job-42 before restarting",
                blockers=("worker queue congested",),
                running_jobs=(
                    TaskRunningJob(
                        job_id="job-42",
                        status_command="ssh worker status job-42",
                        observed_status=TaskRunningJobStatus.RUNNING,
                    ),
                ),
            ),
            now="2026-12-02T01:00:00Z",
        )
        self.assertEqual(blocked.state, TaskState.IN_PROGRESS)
        self.assertEqual(blocked.owner.actor_id, "agent-a")  # type: ignore[union-attr]

        # Cosmetic ping at +50h updates last_updated_at, not 72h meaningful clock.
        service.checkpoint(
            "TASK-001",
            actor=self.agent_a,
            claim_token=token,
            checkpoint=TaskCheckpoint(
                checkpoint_id="chk-ping",
                recorded_at="2026-12-04T03:00:00Z",
                meaningful_action=False,
                last_completed_action="heartbeat ping",
                current_result="still waiting",
                next_safe_action="inspect job-42",
                running_jobs=(
                    TaskRunningJob(
                        job_id="job-42",
                        status_command="ssh worker status job-42",
                        observed_status=TaskRunningJobStatus.RUNNING,
                    ),
                ),
            ),
            now="2026-12-04T03:00:00Z",
        )

        # At 71h59m59s after last meaningful action: NOT reclaim eligible.
        under_72 = service.show_task("TASK-001", now="2026-12-05T00:59:59Z")
        self.assertFalse(under_72.reclaim_eligible)

        # At exactly 72h00m00s after 2026-12-02T01:00:00Z: reclaim eligible.
        exact_72 = service.show_task("TASK-001", now="2026-12-05T01:00:00Z")
        self.assertTrue(exact_72.reclaim_eligible)
        self.assertEqual(
            exact_72.freshness_status, TaskFreshnessStatus.RECLAIM_ELIGIBLE_72H
        )

        # Reclaim fails closed without live-job inspection confirmation.
        with self.assertRaises(TaskError) as job_err:
            service.reclaim(
                "TASK-001",
                actor=self.agent_b,
                observed_generation=exact_72.generation,
                observed_claim_generation=exact_72.claim_generation,
                observed_last_meaningful_action_at=exact_72.last_meaningful_action_at,
                inspected_live_jobs=False,
                now="2026-12-05T01:00:00Z",
            )
        self.assertEqual(job_err.exception.code, "task.reclaim_live_jobs_uninspected")

        # Concurrent owner meaningful renewal invalidates stale reclaim request.
        with self.assertRaises(TaskError) as stale_obs:
            service.reclaim(
                "TASK-001",
                actor=self.agent_b,
                observed_generation=exact_72.generation,
                observed_claim_generation=exact_72.claim_generation,
                observed_last_meaningful_action_at="2026-12-02T00:00:00Z",
                inspected_live_jobs=True,
                now="2026-12-05T01:00:00Z",
            )
        self.assertEqual(
            stale_obs.exception.code, "task.reclaim_invalidated_by_activity"
        )

        # Future-dated / uncertain clock refuses expiry rather than silently reclaiming.
        future_view = service.show_task("TASK-001", now="2026-12-02T00:30:00Z")
        self.assertEqual(
            future_view.freshness_status, TaskFreshnessStatus.UNCERTAIN_CLOCK
        )
        self.assertFalse(future_view.reclaim_eligible)

        # Explicit reclaim with inspected_live_jobs=True retains prior owner &
        # checkpoint, advances claim_generation, and invalidates old token.
        reclaimed = service.reclaim(
            "TASK-001",
            actor=self.agent_b,
            observed_generation=exact_72.generation,
            observed_claim_generation=exact_72.claim_generation,
            observed_last_meaningful_action_at=exact_72.last_meaningful_action_at,
            inspected_live_jobs=True,
            now="2026-12-05T01:05:00Z",
        )
        self.assertEqual(reclaimed.state, TaskState.UNCLAIMED)
        self.assertEqual(reclaimed.claim_generation, 1)
        self.assertEqual(reclaimed.prior_owners[-1].actor.actor_id, "agent-a")
        self.assertIsNotNone(reclaimed.checkpoint)
        self.assertEqual(reclaimed.checkpoint.checkpoint_id, "chk-ping")  # type: ignore[union-attr]

        # Late recovering old worker's token is rejected.
        with self.assertRaises(TaskError) as fenced:
            service.verify_claim(
                "TASK-001",
                actor_id="agent-a",
                claim_token=token,
                now="2026-12-05T01:06:00Z",
            )
        self.assertEqual(fenced.exception.code, "task.claim_not_owned")

        # Uncertain timestamp event in ledger also blocks reclaim.
        ledger = service.store.load()
        uncertain_ledger = TaskLedger(
            project_identity=ledger.project_identity,
            current_milestone=ledger.current_milestone,
            milestone_history=ledger.milestone_history,
            imported_issues=ledger.imported_issues,
            events=(
                *ledger.events,
                TaskEvent(
                    event_id="evt-uncertain-claim",
                    event_kind=TaskEventKind.CLAIM_WON,
                    occurred_at=None,
                    timestamp_source=TaskTimestampSource.UNCERTAIN,
                    project_identity=ledger.project_identity,
                    work_id="TASK-001",
                    milestone_id="1.5.0",
                    generation=1,
                    claim_generation=1,
                    actor=self.agent_b,
                    claim_token="claim-uncertain",
                ),
            ),
        )
        with self.assertRaises(TaskError) as unc_err:
            reclaim_stale_claim(
                uncertain_ledger,
                _SAMPLE_ROADMAP,
                "TASK-001",
                actor=self.human,
                roadmap_path="docs/roadmap/active-work.md",
                observed_generation=1,
                observed_claim_generation=1,
                inspected_live_jobs=True,
                now="2026-12-20T00:00:00Z",
            )
        self.assertEqual(unc_err.exception.code, "task.reclaim_clock_uncertain")

    # Criterion 5: GitHub/GitLab adapter round trips + custom test adapter
    def test_criterion_5_github_gitlab_and_custom_adapters(self) -> None:
        gh_comments: list[dict[str, object]] = []
        gh_calls: list[tuple[str, ...]] = []

        def fake_gh(cmd: tuple[str, ...]) -> subprocess.CompletedProcess[bytes]:
            gh_calls.append(cmd)
            endpoint = cmd[2]
            if endpoint.startswith("repos/org/repo/issues?"):
                return _ok_proc(
                    [
                        {
                            "number": 55,
                            "title": "GitHub intake item",
                            "body": "Details",
                            "state": "open",
                            "html_url": "https://github.com/org/repo/issues/55",
                            "created_at": "2026-12-10T09:00:00Z",
                            "updated_at": "2026-12-10T09:05:00Z",
                            "milestone": {"title": "1.5.0"},
                            "assignees": [{"login": "jordanhubbard"}],
                        },
                        {
                            "number": 56,
                            "title": "A PR not an issue",
                            "pull_request": {},
                        },
                    ]
                )
            if endpoint == "repos/org/repo/issues/55/comments" and "-X" in cmd:
                body_arg = next(a for a in cmd if a.startswith("body="))[5:]
                comment = {
                    "id": 200 + len(gh_comments),
                    "body": body_arg,
                    "created_at": f"2026-12-10T10:0{len(gh_comments)}:00Z",
                }
                gh_comments.append(comment)
                return _ok_proc(comment)
            if endpoint.startswith("repos/org/repo/issues/55/comments?"):
                return _ok_proc(gh_comments)
            if endpoint.startswith("repos/org/repo/milestones?"):
                return _ok_proc([{"number": 7, "title": "1.5.0"}])
            return _ok_proc({"ok": True})

        gh = GitHubTaskAdapter("org/repo", runner=fake_gh)
        self.assertFalse(gh.capabilities().conditional_update)
        self.assertTrue(gh.capabilities().read_back_verification)
        service = ProjectTaskService.for_project(self.root, adapter=gh)
        imported = service.import_issues(
            None, actor=self.human, now="2026-12-10T10:00:00Z"
        )
        self.assertEqual(imported["imported_work_ids"], ["ISSUE-055"])
        service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:01:00Z")
        service.promote(
            "ISSUE-055",
            actor=self.human,
            sync_provider=True,
            now="2026-12-10T10:02:00Z",
        )
        claimed = service.claim(
            "ISSUE-055", actor=self.agent_a, now="2026-12-10T10:03:00Z"
        )
        self.assertEqual(claimed.owner.actor_id, "agent-a")  # type: ignore[union-attr]
        read_back = gh.read_events(
            work_id="ISSUE-055", source_reference=claimed.source_reference
        )
        self.assertGreaterEqual(len(read_back), 2)
        self.assertEqual(read_back[0].timestamp_source, TaskTimestampSource.PROVIDER)
        self.assertTrue(any("assignees[]=agent-a-bot" in c for c in gh_calls))

        # GitLab adapter round trip.
        gl_notes: list[dict[str, object]] = []

        def fake_glab(cmd: tuple[str, ...]) -> subprocess.CompletedProcess[bytes]:
            endpoint = cmd[2]
            if endpoint.startswith("projects/grp%2Fapp/issues?"):
                return _ok_proc(
                    [
                        {
                            "iid": 9,
                            "title": "GitLab issue",
                            "description": "Body",
                            "state": "opened",
                            "web_url": "https://gitlab.example/grp/app/-/issues/9",
                            "created_at": "2026-12-10T09:00:00Z",
                            "updated_at": "2026-12-10T09:05:00Z",
                            "milestone": None,
                            "assignees": [],
                        }
                    ]
                )
            if endpoint == "projects/grp%2Fapp/issues/9/notes" and "-X" in cmd:
                body_arg = next(a for a in cmd if a.startswith("body="))[5:]
                note = {
                    "id": 500 + len(gl_notes),
                    "body": body_arg,
                    "created_at": "2026-12-10T10:10:00Z",
                }
                gl_notes.append(note)
                return _ok_proc(note)
            if endpoint.startswith("projects/grp%2Fapp/issues/9/notes?"):
                return _ok_proc(gl_notes)
            if endpoint.startswith("projects/grp%2Fapp/milestones"):
                return _ok_proc([{"id": 12, "title": "1.5.0"}])
            if endpoint.startswith("users?username="):
                return _ok_proc([{"id": 77}])
            return _ok_proc({"ok": True})

        gl = GitLabTaskAdapter("grp/app", runner=fake_glab)
        gl_issues = gl.list_issues()
        self.assertEqual(len(gl_issues), 1)
        self.assertIsNone(gl_issues[0].source_reference.source_milestone)
        gl_ref = gl_issues[0].source_reference
        gl.sync_milestone(gl_ref, "1.5.0")
        gl.sync_assignee(gl_ref, self.agent_a)
        evt = TaskEvent(
            event_id="evt-gl-1",
            event_kind=TaskEventKind.CLAIM_ATTEMPTED,
            occurred_at="2026-12-10T10:10:00Z",
            timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
            project_identity=TEST_PROJECT_ID,
            work_id="ISSUE-009",
            milestone_id="1.5.0",
            generation=1,
            claim_generation=0,
            actor=self.agent_a,
            claim_token="tok-gl",
        )
        persisted = gl.append_event(evt, source_reference=gl_ref)
        self.assertEqual(persisted.provider_order, 500)
        self.assertEqual(
            len(gl.read_events(work_id="ISSUE-009", source_reference=gl_ref)), 1
        )

        # Derived/skill extension test adapter via TaskAdapterRegistry.
        class _InMemorySkillAdapter:
            def __init__(self) -> None:
                self.events: list[TaskEvent] = []

            def capabilities(self) -> TaskAdapterCapabilities:
                return TaskAdapterCapabilities(
                    adapter_id="skill-jira-example",
                    provider="derived-example",
                    version="1",
                    observable_revisions=True,
                    provider_timestamps=True,
                    provider_event_order=True,
                    milestones=False,
                    logical_actor_distinction=True,
                    visible_assignment=False,
                    read_back_verification=True,
                    conditional_update=False,
                    can_authorize_work=True,
                )

            def list_issues(self) -> tuple[ExternalIssueRecord, ...]:
                return (
                    ExternalIssueRecord(
                        source_reference=TaskSourceReference(
                            provider="derived-example",
                            repository="team/board",
                            issue_id="PROJ-42",
                        ),
                        title="Derived adapter issue",
                    ),
                )

            def read_events(
                self, *, work_id=None, source_reference=None
            ) -> tuple[TaskEvent, ...]:
                return tuple(
                    e for e in self.events if work_id is None or e.work_id == work_id
                )

            def append_event(
                self, event: TaskEvent, *, source_reference=None
            ) -> TaskEvent:
                raw = event.to_dict()
                raw["provider_order"] = len(self.events) + 1
                raw_no_id = {k: v for k, v in raw.items() if k != "identity"}
                raw["identity"] = canonical_identity(raw_no_id).uri
                enriched = TaskEvent.from_dict(raw)
                self.events.append(enriched)
                return enriched

            def sync_milestone(self, source_reference, milestone_id) -> None:
                return None

            def sync_assignee(self, source_reference, actor) -> None:
                return None

        registry = TaskAdapterRegistry()
        skill_adapter = _InMemorySkillAdapter()
        registry.register(skill_adapter)
        derived_root = Path(self.tmp.name).resolve() / "derived"
        (derived_root / "docs" / "roadmap").mkdir(parents=True)
        (derived_root / "docs" / "roadmap" / "active-work.md").write_text(
            _SAMPLE_ROADMAP, encoding="utf-8"
        )
        derived_svc = ProjectTaskService.for_project(
            derived_root, adapter=registry.get("skill-jira-example")
        )
        derived_svc.import_issues(None, actor=self.human, now="2026-12-10T10:00:00Z")
        derived_svc.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:01:00Z")
        derived_svc.promote(
            "DERIVEDE-PROJ42", actor=self.human, now="2026-12-10T10:02:00Z"
        )
        derived_claim = derived_svc.claim(
            "DERIVEDE-PROJ42", actor=self.agent_a, now="2026-12-10T10:03:00Z"
        )
        self.assertEqual(derived_claim.state, TaskState.IN_PROGRESS)

    # Criterion 6: Queue-first guidance, singular/plural delegates, skill parity
    def test_criterion_6_queue_first_delegates_and_template_parity(self) -> None:
        proj_root = Path(self.tmp.name).resolve() / "init-proj"
        initialize_root(proj_root, agent_entrypoints=("AGENT.md", "AGENTS.md"))
        # Verify singular AGENT.md and plural AGENTS.md both delegate to SKILL.md.
        self.assertTrue((proj_root / "AGENT.md").is_file())
        self.assertTrue((proj_root / "AGENTS.md").is_file())
        self.assertIn("litai task queue", (proj_root / "AGENTS.md").read_text())
        self.assertIn("SKILL.md", (proj_root / "AGENT.md").read_text())
        audit = audit_agent_entrypoints(load_project(proj_root))
        self.assertTrue(audit["ready"])
        paths = {entry["path"] for entry in audit["entries"]}
        self.assertIn("AGENT.md", paths)
        self.assertIn("AGENTS.md", paths)

        # Verify generated project receives manage-project-tasks + nested deltas.
        repo_root = Path(__file__).resolve().parents[2]
        framework_root = load_project(proj_root).framework_root
        for rel in (
            "skills/agent/manage-project-tasks/SKILL.md",
            "skills/agent/manage-project-tasks/select/SKILL.md",
            "skills/agent/manage-project-tasks/checkpoint/SKILL.md",
            "skills/agent/manage-project-tasks/recovery/SKILL.md",
        ):
            self.assertEqual(
                (framework_root / rel).read_bytes(), (repo_root / rel).read_bytes()
            )

        # Queue orders caller's own in-progress tasks before ready unclaimed tasks.
        service = ProjectTaskService.for_project(self.root)
        service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:00:00Z")
        service.promote("TASK-001", actor=self.human, now="2026-12-10T10:01:00Z")
        service.claim("TASK-001", actor=self.agent_a, now="2026-12-10T10:02:00Z")
        queue_a = service.queue(actor_id="agent-a", now="2026-12-10T10:05:00Z")
        self.assertEqual([t.work_id for t in queue_a.own_in_progress], ["TASK-001"])
        self.assertEqual(queue_a.other_in_progress, ())
        queue_b = service.queue(actor_id="agent-b", now="2026-12-10T10:05:00Z")
        self.assertEqual(queue_b.own_in_progress, ())
        self.assertEqual([t.work_id for t in queue_b.other_in_progress], ["TASK-001"])

    # Criterion 7: Evidence-bound completion, cycle/state check, contained layout
    def test_criterion_7_evidence_bound_completion_and_contained_layout(self) -> None:
        service = ProjectTaskService.for_project(self.root)
        service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:00:00Z")
        service.promote("TASK-001", actor=self.human, now="2026-12-10T10:01:00Z")
        claimed = service.claim(
            "TASK-001", actor=self.agent_a, now="2026-12-10T10:02:00Z"
        )
        token = claimed.claim_token
        assert token is not None

        # Refuses completion without evidence.
        with self.assertRaises(TaskError) as no_ev:
            service.complete(
                "TASK-001",
                actor=self.agent_a,
                claim_token=token,
                evidence_refs=(),
                now="2026-12-10T10:10:00Z",
            )
        self.assertEqual(no_ev.exception.code, "task.completion_evidence_required")

        # Refuses completion while roadmap checkboxes remain unchecked.
        with self.assertRaises(TaskError) as unchecked:
            service.complete(
                "TASK-001",
                actor=self.agent_a,
                claim_token=token,
                evidence_refs=("pytest:100%",),
                now="2026-12-10T10:10:00Z",
            )
        self.assertEqual(unchecked.exception.code, "task.roadmap_checklist_incomplete")

        # Check off implementation & evidence -> completion succeeds and marks [x].
        roadmap_file = self.root / "docs" / "roadmap" / "active-work.md"
        roadmap_file.write_text(_CHECKED_TASK_001, encoding="utf-8")
        completed = service.complete(
            "TASK-001",
            actor=self.agent_a,
            claim_token=token,
            evidence_refs=("receipt://sha256:deadbeef",),
            now="2026-12-10T10:15:00Z",
        )
        self.assertEqual(completed.state, TaskState.COMPLETED)
        self.assertEqual(completed.completion_evidence, ("receipt://sha256:deadbeef",))
        self.assertIn("### [x] TASK-001", roadmap_file.read_text(encoding="utf-8"))
        # Completed tasks never become stale even months later.
        later = service.show_task("TASK-001", now="2027-06-01T00:00:00Z")
        self.assertFalse(later.stale_warning)
        self.assertFalse(later.reclaim_eligible)
        self.assertEqual(later.freshness_status, TaskFreshnessStatus.INACTIVE)

        # Cyclic roadmap dependency fails closed during validation.
        cyclic_roadmap = """# Active work

### [ ] CYC-001 — Cycle A

- **Depends on:** none
- **Completion prerequisites:** CYC-002
- **Implementation:**
  - [ ] Step A
- **Evidence:**
  - [ ] Proof A

### [ ] CYC-002 — Cycle B

- **Depends on:** none
- **Completion prerequisites:** CYC-001
- **Implementation:**
  - [ ] Step B
- **Evidence:**
  - [ ] Proof B
"""
        with self.assertRaises(TaskError) as cyc:
            parse_roadmap_items(cyclic_roadmap)
        self.assertEqual(cyc.exception.code, "roadmap.dependency_cycle")

        # Contained litai/ layout binds to litai/docs/roadmap and litai/.literate.
        contained = Path(self.tmp.name).resolve() / "contained-app"
        (contained / "litai" / "docs" / "roadmap").mkdir(parents=True)
        (contained / "litai" / "docs" / "roadmap" / "active-work.md").write_text(
            _CHECKED_TASK_001, encoding="utf-8"
        )
        c_service = ProjectTaskService.for_project(contained)
        self.assertEqual(
            c_service.context.roadmap_relative_path, "litai/docs/roadmap/active-work.md"
        )
        c_service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:00:00Z")
        self.assertTrue(
            (contained / "litai" / ".literate" / "tasks" / "ledger.json").is_file()
        )
        self.assertFalse((contained / ".literate").exists())

    def test_for_project_discovers_root_contained_and_uninitialized_projects(
        self,
    ) -> None:
        # 1. Root-layout project with literate.project.json (root and subdirectory).
        root_proj = Path(self.tmp.name).resolve() / "managed-root"
        root_def = _definition(project_id="managed-root")
        ProjectConfigurationStore(root_proj).create(root_def)
        (root_proj / "docs" / "roadmap").mkdir(parents=True)
        (root_proj / "docs" / "roadmap" / "active-work.md").write_text(
            _SAMPLE_ROADMAP, encoding="utf-8"
        )
        nested_dir = root_proj / "src" / "pkg"
        nested_dir.mkdir(parents=True)

        for target in (root_proj, nested_dir):
            service = ProjectTaskService.for_project(target)
            self.assertEqual(service.context.root, root_proj)
            self.assertIsNone(service.context.framework_directory)
            self.assertEqual(service.context.project_identity, root_def.identity.uri)
            self.assertEqual(
                service.context.roadmap_relative_path, "docs/roadmap/active-work.md"
            )
            queue = service.queue(actor_id="agent-a", now="2026-12-10T10:00:00Z")
            self.assertEqual(queue.project_identity, root_def.identity.uri)
            self.assertEqual(queue.backlog_count, 2)
            self.assertEqual(queue.roadmap_path, "docs/roadmap/active-work.md")
        self.assertFalse((root_proj / ".literate").exists())

        # 2. Contained litai/ project with litai/literate.project.json.
        contained_proj = Path(self.tmp.name).resolve() / "managed-contained"
        contained_def = _definition(
            project_id="managed-contained", framework_directory="litai"
        )
        ProjectConfigurationStore(contained_proj).create(contained_def)
        (contained_proj / "litai" / "docs" / "roadmap").mkdir(parents=True)
        (contained_proj / "litai" / "docs" / "roadmap" / "active-work.md").write_text(
            _SAMPLE_ROADMAP, encoding="utf-8"
        )
        contained_sub = contained_proj / "app" / "sub"
        contained_sub.mkdir(parents=True)

        for target in (contained_proj, contained_proj / "litai", contained_sub):
            service = ProjectTaskService.for_project(target)
            self.assertEqual(service.context.root, contained_proj)
            self.assertEqual(service.context.framework_directory, "litai")
            self.assertEqual(
                service.context.project_identity, contained_def.identity.uri
            )
            self.assertEqual(
                service.context.roadmap_relative_path,
                "litai/docs/roadmap/active-work.md",
            )
            queue = service.queue(actor_id="agent-a", now="2026-12-10T10:00:00Z")
            self.assertEqual(queue.project_identity, contained_def.identity.uri)
            self.assertEqual(queue.backlog_count, 2)
        self.assertFalse((contained_proj / ".literate").exists())
        self.assertFalse((contained_proj / "litai" / ".literate").exists())

        service = ProjectTaskService.for_project(contained_proj)
        service.set_milestone("1.5.0", actor=self.human, now="2026-12-10T10:01:00Z")
        self.assertTrue(
            (contained_proj / "litai" / ".literate" / "tasks" / "ledger.json").is_file()
        )
        self.assertFalse((contained_proj / ".literate").exists())

        # 3. Uninitialized directory fallback (root and litai/ roadmap layouts).
        uninit_root = Path(self.tmp.name).resolve() / "uninit-plain"
        (uninit_root / "docs" / "roadmap").mkdir(parents=True)
        (uninit_root / "docs" / "roadmap" / "active-work.md").write_text(
            _SAMPLE_ROADMAP, encoding="utf-8"
        )
        expected_plain_id = canonical_identity(
            {
                "schema": "literate-ai/uninitialized-project-root@1",
                "name": uninit_root.name,
            }
        ).uri
        uninit_service = ProjectTaskService.for_project(uninit_root)
        self.assertEqual(uninit_service.context.root, uninit_root)
        self.assertIsNone(uninit_service.context.framework_directory)
        self.assertEqual(uninit_service.context.project_identity, expected_plain_id)
        self.assertEqual(
            uninit_service.context.roadmap_relative_path, "docs/roadmap/active-work.md"
        )

        uninit_contained = Path(self.tmp.name).resolve() / "uninit-contained"
        (uninit_contained / "litai" / "docs" / "roadmap").mkdir(parents=True)
        (uninit_contained / "litai" / "docs" / "roadmap" / "active-work.md").write_text(
            _SAMPLE_ROADMAP, encoding="utf-8"
        )
        expected_contained_id = canonical_identity(
            {
                "schema": "literate-ai/uninitialized-project-root@1",
                "name": uninit_contained.name,
            }
        ).uri
        uninit_c_service = ProjectTaskService.for_project(uninit_contained)
        self.assertEqual(uninit_c_service.context.root, uninit_contained)
        self.assertEqual(uninit_c_service.context.framework_directory, "litai")
        self.assertEqual(
            uninit_c_service.context.project_identity, expected_contained_id
        )
        self.assertEqual(
            uninit_c_service.context.roadmap_relative_path,
            "litai/docs/roadmap/active-work.md",
        )

    def test_parse_roadmap_items_resolves_headings_with_inline_code_spans(
        self,
    ) -> None:
        roadmap = (
            "# Active work\n\n"
            "### [x] RELEASE-005 — Make the release gate's execution target "
            "explicit (`--target github|gitlab|local`)\n\n"
            "- **Depends on:** none\n"
            "- **Completion prerequisites:** none\n\n"
            "### [ ] CODE-001 — Support `litai task queue` inside `litai/` projects\n\n"
            "- **Depends on:** none\n"
            "- **Completion prerequisites:** none\n"
        )
        items = parse_roadmap_items(roadmap)
        anchors = markdown_anchors(roadmap)
        self.assertEqual(set(items), {"RELEASE-005", "CODE-001"})
        for item in items.values():
            self.assertIn(item.roadmap_anchor, anchors)
