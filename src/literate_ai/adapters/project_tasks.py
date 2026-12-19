"""Adapters for local task storage and GitHub/GitLab task backends (ADR 0083)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
import urllib.parse
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

from literate_ai.adapters._processes import run_with_tree_kill
from literate_ai.adapters.project_tracker import (
    ProjectTrackerError,
    inspect_project_tracker,
)
from literate_ai.adapters.roadmap_dependencies import require_project_roadmap_acyclic
from literate_ai.application.project_tasks import (
    TaskError,
    attempt_and_resolve_claim,
    build_task_queue_view,
    complete_task,
    configure_milestone,
    intake_issue,
    parse_roadmap_items,
    project_tasks,
    promote_task,
    reclaim_stale_claim,
    record_checkpoint,
    release_claim,
    validate_task_ledger_against_roadmap,
    verify_claim_ownership,
)
from literate_ai.application.roadmap_dependencies import RoadmapDependencyError
from literate_ai.application.roadmap_paths import RoadmapPaths
from literate_ai.contracts.identity import canonical_identity
from literate_ai.contracts.project_tasks import (
    TaskActor,
    TaskAdapterCapabilities,
    TaskCheckpoint,
    TaskEvent,
    TaskEventKind,
    TaskLedger,
    TaskQueueView,
    TaskRecord,
    TaskSourceReference,
    TaskTimestampSource,
    format_utc_timestamp,
    parse_utc_timestamp,
)
from literate_ai.ports.tasks import ExternalIssueRecord, TaskBackendAdapter
from literate_ai.projects import discover_project

_COMMAND_TIMEOUT_SECONDS = 30
_EVENT_MARKER_PREFIX = "<!-- literate-ai-task-event:v1 "
_EVENT_MARKER_SUFFIX = " -->"
_EVENT_MARKER_RE = re.compile(
    r"<!--\s*literate-ai-task-event:v1\s+(?P<payload>\{.*?\})\s*-->",
    re.S,
)

CommandRunner = Callable[[tuple[str, ...]], subprocess.CompletedProcess[bytes]]


def _default_command_runner(
    command: tuple[str, ...],
) -> subprocess.CompletedProcess[bytes]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}
    }
    env["GH_PROMPT_DISABLED"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return run_with_tree_kill(
        command,
        env=env,
        timeout=_COMMAND_TIMEOUT_SECONDS,
        check=False,
    )


def _require_safe_project_path(root: Path, relative: str) -> Path:
    resolved_root = root.resolve()
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise TaskError(
            "task.path_invalid",
            f"unsafe project-relative path: {relative}",
        )
    current = resolved_root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise TaskError(
                "task.path_symlink_forbidden",
                f"symlinked task/roadmap path is forbidden: {relative}",
            )
        if (
            current.is_dir()
            and (current / ".git").exists()
            and current != resolved_root
        ):
            raise TaskError(
                "task.nested_git_forbidden",
                f"nested git repository path is forbidden: {relative}",
            )
    return resolved_root / rel


def _write_atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def encode_provider_task_event(event: TaskEvent) -> str:
    """Serialize one TaskEvent into a deterministic provider comment payload."""

    compact = json.dumps(event.to_dict(), sort_keys=True, separators=(",", ":"))
    summary = (
        f"Literate AI task event `{event.event_kind.value}` "
        f"(work={event.work_id or 'project'}, "
        f"milestone={event.milestone_id or 'none'}, "
        f"gen={event.generation}, claim_gen={event.claim_generation}, "
        f"actor={event.actor.actor_id})"
    )
    return f"{summary}\n{_EVENT_MARKER_PREFIX}{compact}{_EVENT_MARKER_SUFFIX}"


def decode_provider_task_events(
    body: str,
    *,
    provider_order: int | None = None,
    provider_created_at: str | None = None,
) -> tuple[TaskEvent, ...]:
    """Decode structured TaskEvents from a provider comment/note body."""

    events: list[TaskEvent] = []
    for match in _EVENT_MARKER_RE.finditer(body):
        raw_payload = match.group("payload")
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        mutated = False
        if provider_order is not None:
            payload["provider_order"] = provider_order
            mutated = True
        if provider_created_at is not None:
            try:
                parse_utc_timestamp(provider_created_at, "provider_created_at")
            except ValueError:
                payload["occurred_at"] = None
                payload["timestamp_source"] = TaskTimestampSource.UNCERTAIN.value
            else:
                payload["occurred_at"] = provider_created_at
                payload["timestamp_source"] = TaskTimestampSource.PROVIDER.value
            mutated = True
        if mutated:
            body_for_hash = {k: v for k, v in payload.items() if k != "identity"}
            payload["identity"] = canonical_identity(body_for_hash).uri
        try:
            events.append(TaskEvent.from_dict(payload))
        except (ValueError, TypeError, KeyError):
            continue
    return tuple(events)


class LocalProjectTaskStore:
    """Project-local append-only task ledger stored under the framework root."""

    def __init__(
        self,
        root: Path,
        *,
        project_identity: str,
        framework_directory: str | None = None,
    ) -> None:
        self.root = root.resolve()
        self.project_identity = project_identity
        self.framework_directory = framework_directory
        prefix = f"{framework_directory}/" if framework_directory else ""
        self.ledger_relative_path = f"{prefix}.literate/tasks/ledger.json"
        self.lock_relative_path = f"{prefix}.literate/tasks/ledger.lock"

    @property
    def ledger_path(self) -> Path:
        return _require_safe_project_path(self.root, self.ledger_relative_path)

    @property
    def lock_path(self) -> Path:
        return _require_safe_project_path(self.root, self.lock_relative_path)

    def capabilities(self) -> TaskAdapterCapabilities:
        return TaskAdapterCapabilities(
            adapter_id="local-ledger",
            provider="local",
            version="1",
            observable_revisions=True,
            provider_timestamps=True,
            provider_event_order=True,
            milestones=True,
            logical_actor_distinction=True,
            visible_assignment=True,
            read_back_verification=True,
            conditional_update=True,
            can_authorize_work=True,
        )

    @contextlib.contextmanager
    def exclusive_lock(self) -> Iterator[None]:
        from literate_ai._portable_lock import (
            acquire_descriptor_lock,
            release_descriptor_lock,
        )

        lock_file = self.lock_path
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        flags = (
            os.O_CREAT
            | os.O_RDWR
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        descriptor = os.open(lock_file, flags, 0o600)
        locked = False
        try:
            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"\0")
                os.lseek(descriptor, 0, os.SEEK_SET)
            acquire_descriptor_lock(descriptor, lock_file)
            locked = True
            yield
        finally:
            if locked:
                try:
                    release_descriptor_lock(descriptor)
                except OSError:
                    pass
            os.close(descriptor)

    def load(self) -> TaskLedger:
        path = self.ledger_path
        if not path.exists():
            return TaskLedger(project_identity=self.project_identity)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TaskError(
                "task.ledger_unreadable",
                f"could not read task ledger at {self.ledger_relative_path}: {exc}",
            ) from exc
        if not isinstance(raw, Mapping):
            raise TaskError(
                "task.ledger_invalid",
                f"task ledger at {self.ledger_relative_path} must be a JSON object",
            )
        try:
            return TaskLedger.from_dict(raw)
        except (ValueError, TypeError) as exc:
            raise TaskError(
                "task.ledger_invalid",
                f"invalid task ledger at {self.ledger_relative_path}: {exc}",
            ) from exc

    def save(self, ledger: TaskLedger) -> Path:
        path = self.ledger_path
        serialized = json.dumps(ledger.to_dict(), indent=2, sort_keys=True) + "\n"
        _write_atomic_text(path, serialized)
        return path

    # TaskBackendAdapter protocol methods
    def list_issues(self) -> tuple[ExternalIssueRecord, ...]:
        return ()

    def read_events(
        self,
        *,
        work_id: str | None = None,
        source_reference: TaskSourceReference | None = None,
    ) -> tuple[TaskEvent, ...]:
        ledger = self.load()
        if work_id is None:
            return ledger.events
        return tuple(event for event in ledger.events if event.work_id == work_id)

    def append_event(
        self,
        event: TaskEvent,
        *,
        source_reference: TaskSourceReference | None = None,
    ) -> TaskEvent:
        with self.exclusive_lock():
            ledger = self.load()
            if any(existing.event_id == event.event_id for existing in ledger.events):
                return event
            updated = TaskLedger(
                project_identity=ledger.project_identity,
                current_milestone=ledger.current_milestone,
                milestone_history=ledger.milestone_history,
                imported_issues=ledger.imported_issues,
                events=(*ledger.events, event),
            )
            self.save(updated)
        return event

    def sync_milestone(
        self,
        source_reference: TaskSourceReference,
        milestone_id: str,
    ) -> None:
        return None

    def sync_assignee(
        self,
        source_reference: TaskSourceReference,
        actor: TaskActor | None,
    ) -> None:
        return None


class GitHubTaskAdapter:
    """GitHub Issues task adapter using ``gh api`` with read-back claim resolution."""

    def __init__(
        self,
        repository: str,
        *,
        runner: CommandRunner | None = None,
    ) -> None:
        if not repository or "/" not in repository:
            raise TaskError(
                "task.github_repository_invalid",
                f"GitHub repository must be 'owner/repo', got: {repository!r}",
            )
        self.repository = repository
        self._runner = runner or _default_command_runner

    def capabilities(self) -> TaskAdapterCapabilities:
        return TaskAdapterCapabilities(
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

    def _gh_json(self, *args: str) -> object:
        command = ("gh", "api", *args)
        try:
            result = self._runner(command)
        except FileNotFoundError as exc:
            raise TaskError(
                "task.github_cli_unavailable",
                "gh CLI is required for GitHub task adapter operations",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TaskError(
                "task.github_cli_timeout",
                "gh CLI timed out during GitHub task adapter operation",
            ) from exc
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise TaskError(
                "task.github_api_failed",
                f"gh api failed (exit {result.returncode}): "
                f"{stderr or 'unknown error'}",
            )
        stdout = result.stdout.decode("utf-8", errors="strict").strip()
        if not stdout:
            return {}
        try:
            return json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise TaskError(
                "task.github_response_invalid",
                f"gh api returned invalid JSON: {exc}",
            ) from exc

    def list_issues(self) -> tuple[ExternalIssueRecord, ...]:
        raw = self._gh_json(f"repos/{self.repository}/issues?state=open&per_page=100")
        if not isinstance(raw, list):
            raise TaskError(
                "task.github_response_invalid",
                "GitHub issues listing must return a JSON list",
            )
        records: list[ExternalIssueRecord] = []
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            if "pull_request" in entry:
                continue
            number = entry.get("number")
            title = entry.get("title")
            if number is None or not isinstance(title, str):
                continue
            milestone_obj = entry.get("milestone")
            source_milestone = (
                str(milestone_obj["title"])
                if isinstance(milestone_obj, Mapping) and milestone_obj.get("title")
                else None
            )
            assignees_raw = entry.get("assignees") or []
            assignees = tuple(
                str(a["login"])
                for a in assignees_raw
                if isinstance(a, Mapping) and a.get("login")
            )
            ref = TaskSourceReference(
                provider="github",
                repository=self.repository,
                issue_id=str(number),
                url=(str(entry["html_url"]) if entry.get("html_url") else None),
                observed_revision=(
                    str(entry["updated_at"]) if entry.get("updated_at") else None
                ),
                source_milestone=source_milestone,
                source_assignees=assignees,
            )
            records.append(
                ExternalIssueRecord(
                    source_reference=ref,
                    title=title,
                    description=str(entry.get("body") or ""),
                    state=str(entry.get("state") or "open"),
                    created_at=(
                        str(entry["created_at"]) if entry.get("created_at") else None
                    ),
                    updated_at=(
                        str(entry["updated_at"]) if entry.get("updated_at") else None
                    ),
                )
            )
        return tuple(records)

    def read_events(
        self,
        *,
        work_id: str | None = None,
        source_reference: TaskSourceReference | None = None,
    ) -> tuple[TaskEvent, ...]:
        if source_reference is None:
            raise TaskError(
                "task.source_reference_required",
                "GitHubTaskAdapter.read_events requires source_reference",
            )
        raw = self._gh_json(
            f"repos/{self.repository}/issues/{source_reference.issue_id}/comments?per_page=100"
        )
        if not isinstance(raw, list):
            raise TaskError(
                "task.github_response_invalid",
                "GitHub issue comments listing must return a JSON list",
            )
        collected: list[TaskEvent] = []
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            body = entry.get("body")
            if not isinstance(body, str):
                continue
            comment_id = entry.get("id")
            provider_order = int(comment_id) if isinstance(comment_id, int) else None
            created_at = str(entry["created_at"]) if entry.get("created_at") else None
            for event in decode_provider_task_events(
                body,
                provider_order=provider_order,
                provider_created_at=created_at,
            ):
                if work_id is None or event.work_id == work_id:
                    collected.append(event)
        return tuple(collected)

    def append_event(
        self,
        event: TaskEvent,
        *,
        source_reference: TaskSourceReference | None = None,
    ) -> TaskEvent:
        if source_reference is None:
            raise TaskError(
                "task.source_reference_required",
                "GitHubTaskAdapter.append_event requires source_reference",
            )
        body = encode_provider_task_event(event)
        raw = self._gh_json(
            f"repos/{self.repository}/issues/{source_reference.issue_id}/comments",
            "-X",
            "POST",
            "-f",
            f"body={body}",
        )
        if not isinstance(raw, Mapping):
            raise TaskError(
                "task.github_response_invalid",
                "GitHub comment creation must return a JSON object",
            )
        comment_id = raw.get("id")
        provider_order = int(comment_id) if isinstance(comment_id, int) else None
        created_at = str(raw["created_at"]) if raw.get("created_at") else None
        decoded = decode_provider_task_events(
            str(raw.get("body") or body),
            provider_order=provider_order,
            provider_created_at=created_at,
        )
        return decoded[0] if decoded else event

    def sync_milestone(
        self,
        source_reference: TaskSourceReference,
        milestone_id: str,
    ) -> None:
        raw = self._gh_json(
            f"repos/{self.repository}/milestones?state=all&per_page=100"
        )
        if not isinstance(raw, list):
            return
        milestone_number: int | None = None
        for entry in raw:
            if isinstance(entry, Mapping) and entry.get("title") == milestone_id:
                num = entry.get("number")
                if isinstance(num, int):
                    milestone_number = num
                    break
        if milestone_number is None:
            created = self._gh_json(
                f"repos/{self.repository}/milestones",
                "-X",
                "POST",
                "-f",
                f"title={milestone_id}",
            )
            if isinstance(created, Mapping) and isinstance(created.get("number"), int):
                milestone_number = int(created["number"])
        if milestone_number is not None:
            self._gh_json(
                f"repos/{self.repository}/issues/{source_reference.issue_id}",
                "-X",
                "PATCH",
                "-F",
                f"milestone={milestone_number}",
            )

    def sync_assignee(
        self,
        source_reference: TaskSourceReference,
        actor: TaskActor | None,
    ) -> None:
        if actor is None:
            self._gh_json(
                f"repos/{self.repository}/issues/{source_reference.issue_id}",
                "-X",
                "PATCH",
                "-f",
                "assignees[]=",
            )
            return
        handle = actor.writer_identity
        if not handle:
            return
        self._gh_json(
            f"repos/{self.repository}/issues/{source_reference.issue_id}",
            "-X",
            "PATCH",
            "-f",
            f"assignees[]={handle}",
        )


class GitLabTaskAdapter:
    """GitLab Issues task adapter using ``glab api`` with read-back claim resolution."""

    def __init__(
        self,
        repository: str,
        *,
        runner: CommandRunner | None = None,
    ) -> None:
        if not repository or "/" not in repository:
            raise TaskError(
                "task.gitlab_repository_invalid",
                f"GitLab repository must be 'group/project', got: {repository!r}",
            )
        self.repository = repository
        self._encoded = urllib.parse.quote(repository, safe="")
        self._runner = runner or _default_command_runner

    def capabilities(self) -> TaskAdapterCapabilities:
        return TaskAdapterCapabilities(
            adapter_id="gitlab-issues",
            provider="gitlab",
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

    def _glab_json(self, *args: str) -> object:
        command = ("glab", "api", *args)
        try:
            result = self._runner(command)
        except FileNotFoundError as exc:
            raise TaskError(
                "task.gitlab_cli_unavailable",
                "glab CLI is required for GitLab task adapter operations",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TaskError(
                "task.gitlab_cli_timeout",
                "glab CLI timed out during GitLab task adapter operation",
            ) from exc
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise TaskError(
                "task.gitlab_api_failed",
                f"glab api failed (exit {result.returncode}): "
                f"{stderr or 'unknown error'}",
            )
        stdout = result.stdout.decode("utf-8", errors="strict").strip()
        if not stdout:
            return {}
        try:
            return json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise TaskError(
                "task.gitlab_response_invalid",
                f"glab api returned invalid JSON: {exc}",
            ) from exc

    def list_issues(self) -> tuple[ExternalIssueRecord, ...]:
        raw = self._glab_json(
            f"projects/{self._encoded}/issues?state=opened&per_page=100"
        )
        if not isinstance(raw, list):
            raise TaskError(
                "task.gitlab_response_invalid",
                "GitLab issues listing must return a JSON list",
            )
        records: list[ExternalIssueRecord] = []
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            iid = entry.get("iid")
            title = entry.get("title")
            if iid is None or not isinstance(title, str):
                continue
            milestone_obj = entry.get("milestone")
            source_milestone = (
                str(milestone_obj["title"])
                if isinstance(milestone_obj, Mapping) and milestone_obj.get("title")
                else None
            )
            assignees_raw = entry.get("assignees") or []
            assignees = tuple(
                str(a["username"])
                for a in assignees_raw
                if isinstance(a, Mapping) and a.get("username")
            )
            ref = TaskSourceReference(
                provider="gitlab",
                repository=self.repository,
                issue_id=str(iid),
                url=(str(entry["web_url"]) if entry.get("web_url") else None),
                observed_revision=(
                    str(entry["updated_at"]) if entry.get("updated_at") else None
                ),
                source_milestone=source_milestone,
                source_assignees=assignees,
            )
            records.append(
                ExternalIssueRecord(
                    source_reference=ref,
                    title=title,
                    description=str(entry.get("description") or ""),
                    state=str(entry.get("state") or "opened"),
                    created_at=(
                        str(entry["created_at"]) if entry.get("created_at") else None
                    ),
                    updated_at=(
                        str(entry["updated_at"]) if entry.get("updated_at") else None
                    ),
                )
            )
        return tuple(records)

    def read_events(
        self,
        *,
        work_id: str | None = None,
        source_reference: TaskSourceReference | None = None,
    ) -> tuple[TaskEvent, ...]:
        if source_reference is None:
            raise TaskError(
                "task.source_reference_required",
                "GitLabTaskAdapter.read_events requires source_reference",
            )
        raw = self._glab_json(
            f"projects/{self._encoded}/issues/{source_reference.issue_id}/notes?per_page=100"
        )
        if not isinstance(raw, list):
            raise TaskError(
                "task.gitlab_response_invalid",
                "GitLab issue notes listing must return a JSON list",
            )
        collected: list[TaskEvent] = []
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            body = entry.get("body")
            if not isinstance(body, str):
                continue
            note_id = entry.get("id")
            provider_order = int(note_id) if isinstance(note_id, int) else None
            created_at = str(entry["created_at"]) if entry.get("created_at") else None
            for event in decode_provider_task_events(
                body,
                provider_order=provider_order,
                provider_created_at=created_at,
            ):
                if work_id is None or event.work_id == work_id:
                    collected.append(event)
        return tuple(collected)

    def append_event(
        self,
        event: TaskEvent,
        *,
        source_reference: TaskSourceReference | None = None,
    ) -> TaskEvent:
        if source_reference is None:
            raise TaskError(
                "task.source_reference_required",
                "GitLabTaskAdapter.append_event requires source_reference",
            )
        body = encode_provider_task_event(event)
        raw = self._glab_json(
            f"projects/{self._encoded}/issues/{source_reference.issue_id}/notes",
            "-X",
            "POST",
            "-f",
            f"body={body}",
        )
        if not isinstance(raw, Mapping):
            raise TaskError(
                "task.gitlab_response_invalid",
                "GitLab note creation must return a JSON object",
            )
        note_id = raw.get("id")
        provider_order = int(note_id) if isinstance(note_id, int) else None
        created_at = str(raw["created_at"]) if raw.get("created_at") else None
        decoded = decode_provider_task_events(
            str(raw.get("body") or body),
            provider_order=provider_order,
            provider_created_at=created_at,
        )
        return decoded[0] if decoded else event

    def sync_milestone(
        self,
        source_reference: TaskSourceReference,
        milestone_id: str,
    ) -> None:
        raw = self._glab_json(f"projects/{self._encoded}/milestones?per_page=100")
        if not isinstance(raw, list):
            return
        found_id: int | None = None
        for entry in raw:
            if isinstance(entry, Mapping) and entry.get("title") == milestone_id:
                mid = entry.get("id")
                if isinstance(mid, int):
                    found_id = mid
                    break
        if found_id is None:
            created = self._glab_json(
                f"projects/{self._encoded}/milestones",
                "-X",
                "POST",
                "-f",
                f"title={milestone_id}",
            )
            if isinstance(created, Mapping) and isinstance(created.get("id"), int):
                found_id = int(created["id"])
        if found_id is not None:
            self._glab_json(
                f"projects/{self._encoded}/issues/{source_reference.issue_id}",
                "-X",
                "PUT",
                "-F",
                f"milestone_id={found_id}",
            )

    def sync_assignee(
        self,
        source_reference: TaskSourceReference,
        actor: TaskActor | None,
    ) -> None:
        if actor is None:
            self._glab_json(
                f"projects/{self._encoded}/issues/{source_reference.issue_id}",
                "-X",
                "PUT",
                "-F",
                "assignee_ids=0",
            )
            return
        handle = actor.writer_identity
        if not handle:
            return
        users = self._glab_json(f"users?username={urllib.parse.quote(handle, safe='')}")
        if isinstance(users, list) and users and isinstance(users[0], Mapping):
            uid = users[0].get("id")
            if isinstance(uid, int):
                self._glab_json(
                    f"projects/{self._encoded}/issues/{source_reference.issue_id}",
                    "-X",
                    "PUT",
                    "-F",
                    f"assignee_ids={uid}",
                )


def create_tracker_task_adapter(
    path: Path,
    *,
    runner: CommandRunner | None = None,
) -> TaskBackendAdapter | None:
    """Resolve a built-in GitHub or GitLab task adapter from Git remotes."""

    try:
        tracker = inspect_project_tracker(path)
    except ProjectTrackerError:
        return None
    forge = tracker.get("forge")
    repository = tracker.get("repository")
    if not isinstance(repository, str) or not repository:
        return None
    if forge == "github":
        return GitHubTaskAdapter(repository, runner=runner)
    if forge == "gitlab":
        return GitLabTaskAdapter(repository, runner=runner)
    return None


@dataclass(frozen=True, slots=True)
class ProjectTaskContext:
    root: Path
    project_identity: str
    framework_directory: str | None
    roadmap_relative_path: str


class ProjectTaskService:
    """Orchestrates roadmap authority, local ledger, and optional task adapters."""

    def __init__(
        self,
        context: ProjectTaskContext,
        *,
        store: LocalProjectTaskStore | None = None,
        adapter: TaskBackendAdapter | None = None,
    ) -> None:
        self.context = context
        self.store = store or LocalProjectTaskStore(
            context.root,
            project_identity=context.project_identity,
            framework_directory=context.framework_directory,
        )
        self.adapter = adapter

    @classmethod
    def for_project(
        cls,
        path: Path,
        *,
        adapter: TaskBackendAdapter | None = None,
    ) -> ProjectTaskService:
        selected = path.expanduser().resolve()
        discovered = discover_project(selected)
        if discovered is not None:
            framework_dir = discovered.definition.framework_directory
            project_id = discovered.definition.identity.uri
            root = discovered.root
        else:
            framework_dir = (
                "litai"
                if (selected / "litai" / "docs" / "roadmap" / "active-work.md").exists()
                and not (selected / "docs" / "roadmap" / "active-work.md").exists()
                else None
            )
            project_id = canonical_identity(
                {
                    "schema": "literate-ai/uninitialized-project-root@1",
                    "name": selected.name,
                }
            ).uri
            root = selected
        roadmap_paths = RoadmapPaths.for_framework(framework_dir)
        ctx = ProjectTaskContext(
            root=root,
            project_identity=project_id,
            framework_directory=framework_dir,
            roadmap_relative_path=roadmap_paths.queue,
        )
        return cls(ctx, adapter=adapter)

    @property
    def active_adapter(self) -> TaskBackendAdapter:
        return self.adapter if self.adapter is not None else self.store

    def _read_roadmap(self) -> tuple[str, Mapping[str, object] | None]:
        roadmap_file = _require_safe_project_path(
            self.context.root, self.context.roadmap_relative_path
        )
        if not roadmap_file.exists():
            raise TaskError(
                "task.roadmap_missing",
                "roadmap authority file not found: "
                f"{self.context.roadmap_relative_path}",
            )
        content = roadmap_file.read_text(encoding="utf-8")
        manifest = self._read_manifest()
        return content, manifest

    def _read_manifest(self) -> Mapping[str, object] | None:
        roadmap_paths = RoadmapPaths.for_framework(self.context.framework_directory)
        policy_path = _require_safe_project_path(
            self.context.root, roadmap_paths.release_policy
        )
        if not policy_path.exists():
            return None
        try:
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TaskError(
                "task.release_policy_invalid",
                f"cannot read release policy {roadmap_paths.release_policy}: {exc}",
            ) from exc
        manifest_rel = (
            policy.get("contributions", {}).get("roadmap_goal_manifest")
            if isinstance(policy, Mapping)
            else None
        )
        if not isinstance(manifest_rel, str):
            return None
        manifest_path = _require_safe_project_path(self.context.root, manifest_rel)
        if not manifest_path.exists():
            raise TaskError(
                "task.release_manifest_missing",
                f"declared release goal manifest missing: {manifest_rel}",
            )
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, Mapping) else None

    def _write_roadmap(self, updated_content: str) -> None:
        try:
            require_project_roadmap_acyclic(
                self.context.root,
                proposed={
                    self.context.roadmap_relative_path: updated_content.encode("utf-8")
                },
                framework_directory=self.context.framework_directory,
            )
        except RoadmapDependencyError as exc:
            raise TaskError(exc.code, exc.message) from exc
        roadmap_file = _require_safe_project_path(
            self.context.root, self.context.roadmap_relative_path
        )
        _write_atomic_text(roadmap_file, updated_content)

    def validate(self, *, now: datetime | str | None = None) -> dict[str, TaskRecord]:
        content, manifest = self._read_roadmap()
        ledger = self.store.load()
        try:
            require_project_roadmap_acyclic(
                self.context.root,
                framework_directory=self.context.framework_directory,
            )
        except RoadmapDependencyError as exc:
            raise TaskError(exc.code, exc.message) from exc
        return validate_task_ledger_against_roadmap(
            ledger,
            content,
            roadmap_path=self.context.roadmap_relative_path,
            manifest=manifest,
            now=now,
        )

    def queue(
        self,
        *,
        actor_id: str | None = None,
        now: datetime | str | None = None,
    ) -> TaskQueueView:
        content, manifest = self._read_roadmap()
        ledger = self.store.load()
        records = validate_task_ledger_against_roadmap(
            ledger,
            content,
            roadmap_path=self.context.roadmap_relative_path,
            manifest=manifest,
            now=now,
        )
        return build_task_queue_view(
            ledger,
            records,
            roadmap_path=self.context.roadmap_relative_path,
            actor_id=actor_id,
            now=now,
        )

    def list_backlog(
        self, *, now: datetime | str | None = None
    ) -> tuple[TaskRecord, ...]:
        records = self.validate(now=now)
        return tuple(
            rec for rec in records.values() if rec.state.value in {"backlog", "demoted"}
        )

    def list_in_progress(
        self,
        *,
        actor_id: str | None = None,
        now: datetime | str | None = None,
    ) -> tuple[TaskRecord, ...]:
        records = self.validate(now=now)
        items = [rec for rec in records.values() if rec.state.value == "in_progress"]
        if actor_id is not None:
            items = [
                rec
                for rec in items
                if rec.owner is not None and rec.owner.actor_id == actor_id
            ]
        return tuple(items)

    def list_stale(
        self, *, now: datetime | str | None = None
    ) -> tuple[TaskRecord, ...]:
        records = self.validate(now=now)
        return tuple(
            rec
            for rec in records.values()
            if rec.stale_warning
            or rec.reclaim_eligible
            or rec.freshness_status.value == "uncertain-clock"
        )

    def show_task(
        self, work_id: str, *, now: datetime | str | None = None
    ) -> TaskRecord:
        records = self.validate(now=now)
        if work_id not in records:
            raise TaskError(
                "task.roadmap_item_missing",
                f"unknown roadmap work item: {work_id}",
            )
        return records[work_id]

    def get_milestone(self) -> dict[str, object]:
        ledger = self.store.load()
        return {
            "project_identity": ledger.project_identity,
            "current_milestone": ledger.current_milestone,
            "milestone_history": [item.to_dict() for item in ledger.milestone_history],
        }

    def set_milestone(
        self,
        milestone_id: str,
        *,
        actor: TaskActor,
        rollover_resolutions: Mapping[str, str] | None = None,
        now: datetime | str | None = None,
    ) -> dict[str, object]:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_ledger, records = configure_milestone(
                ledger,
                content,
                milestone_id,
                actor=actor,
                roadmap_path=self.context.roadmap_relative_path,
                rollover_resolutions=rollover_resolutions,
                manifest=manifest,
                now=now,
            )
            self.store.save(updated_ledger)
        return {
            "project_identity": updated_ledger.project_identity,
            "current_milestone": updated_ledger.current_milestone,
            "active_count": sum(
                1
                for rec in records.values()
                if rec.state.value in {"unclaimed", "in_progress"}
            ),
            "rollover_resolutions": dict(rollover_resolutions or {}),
        }

    def import_issues(
        self,
        issues: Sequence[ExternalIssueRecord] | None = None,
        *,
        actor: TaskActor,
        now: datetime | str | None = None,
    ) -> dict[str, object]:
        source_issues = (
            tuple(issues) if issues is not None else self.active_adapter.list_issues()
        )
        imported_ids: list[str] = []
        changed_ids: list[str] = []
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_content = content
            for issue in source_issues:
                ledger, updated_content, work_id, changed = intake_issue(
                    ledger,
                    updated_content,
                    issue,
                    actor=actor,
                    roadmap_path=self.context.roadmap_relative_path,
                    manifest=manifest,
                    now=now,
                )
                imported_ids.append(work_id)
                if changed:
                    changed_ids.append(work_id)
            if updated_content != content:
                self._write_roadmap(updated_content)
            self.store.save(ledger)
        return {
            "project_identity": ledger.project_identity,
            "imported_work_ids": imported_ids,
            "changed_work_ids": changed_ids,
            "count": len(imported_ids),
        }

    def promote(
        self,
        work_id: str,
        *,
        actor: TaskActor,
        sync_provider: bool = False,
        reactivate: bool = False,
        now: datetime | str | None = None,
    ) -> TaskRecord:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_ledger, record, event = promote_task(
                ledger,
                content,
                work_id,
                actor=actor,
                roadmap_path=self.context.roadmap_relative_path,
                manifest=manifest,
                now=now,
                reactivate=reactivate,
            )
            if (
                sync_provider
                and self.adapter is not None
                and record.source_reference is not None
                and record.milestone_id is not None
            ):
                caps = self.adapter.capabilities()
                if caps.milestones:
                    self.adapter.sync_milestone(
                        record.source_reference, record.milestone_id
                    )
                if caps.provider_event_order:
                    self.adapter.append_event(
                        event, source_reference=record.source_reference
                    )
            self.store.save(updated_ledger)
        return record

    def claim(
        self,
        work_id: str,
        *,
        actor: TaskActor,
        observed_generation: int | None = None,
        observed_claim_generation: int | None = None,
        external_task_binding: str | None = None,
        now: datetime | str | None = None,
    ) -> TaskRecord:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            caps = self.active_adapter.capabilities()
            read_back_events: tuple[TaskEvent, ...] = ()
            provider_order: int | None = None
            timestamp_source = TaskTimestampSource.LOCAL_CLOCK

            # Pre-inspect current record to locate any external source reference.
            roadmap_items = parse_roadmap_items(content, manifest=manifest)
            pre_records = project_tasks(
                ledger,
                roadmap_items,
                roadmap_path=self.context.roadmap_relative_path,
                now=now,
            )
            current = pre_records.get(work_id)

            if (
                self.adapter is not None
                and current is not None
                and current.source_reference is not None
                and caps.can_authorize_work
                and caps.read_back_verification
            ):
                # Non-atomic provider path: append claim attempt then read back.
                attempt_time = (
                    now
                    if isinstance(now, str)
                    else format_utc_timestamp(
                        now
                        if isinstance(now, datetime)
                        else datetime.now(UTC).replace(microsecond=0)
                    )
                )
                provisional_attempt = TaskEvent(
                    event_id=f"claim-attempt-{os.urandom(8).hex()}",
                    event_kind=TaskEventKind.CLAIM_ATTEMPTED,
                    occurred_at=attempt_time,
                    timestamp_source=TaskTimestampSource.LOCAL_CLOCK,
                    project_identity=ledger.project_identity,
                    work_id=work_id,
                    milestone_id=current.milestone_id,
                    generation=current.generation,
                    claim_generation=current.claim_generation,
                    actor=actor,
                    claim_token=f"claim-{os.urandom(16).hex()}",
                    predecessor_state=current.state.value,
                    note="provider claim attempt awaiting read-back verification",
                )
                persisted_attempt = self.adapter.append_event(
                    provisional_attempt,
                    source_reference=current.source_reference,
                )
                read_back_events = self.adapter.read_events(
                    work_id=work_id,
                    source_reference=current.source_reference,
                )
                provider_order = persisted_attempt.provider_order
                timestamp_source = persisted_attempt.timestamp_source
                updated_ledger, record, _attempt, win_event = attempt_and_resolve_claim(
                    ledger,
                    content,
                    work_id,
                    actor=actor,
                    roadmap_path=self.context.roadmap_relative_path,
                    adapter_capabilities=caps,
                    observed_generation=observed_generation,
                    observed_claim_generation=observed_claim_generation,
                    attempt_event_id=persisted_attempt.event_id,
                    claim_token=persisted_attempt.claim_token,
                    external_task_binding=external_task_binding,
                    read_back_events=read_back_events,
                    provider_order=provider_order,
                    timestamp_source=timestamp_source,
                    manifest=manifest,
                    now=now or persisted_attempt.occurred_at,
                )
                self.adapter.append_event(
                    win_event, source_reference=current.source_reference
                )
                if caps.visible_assignment:
                    self.adapter.sync_assignee(current.source_reference, actor)
            else:
                updated_ledger, record, _attempt, _win = attempt_and_resolve_claim(
                    ledger,
                    content,
                    work_id,
                    actor=actor,
                    roadmap_path=self.context.roadmap_relative_path,
                    adapter_capabilities=caps,
                    observed_generation=observed_generation,
                    observed_claim_generation=observed_claim_generation,
                    external_task_binding=external_task_binding,
                    manifest=manifest,
                    now=now,
                )
            self.store.save(updated_ledger)
        return record

    def verify_claim(
        self,
        work_id: str,
        *,
        actor_id: str,
        claim_token: str,
        expected_milestone: str | None = None,
        expected_generation: int | None = None,
        expected_claim_generation: int | None = None,
        now: datetime | str | None = None,
    ) -> TaskRecord:
        content, manifest = self._read_roadmap()
        ledger = self.store.load()
        return verify_claim_ownership(
            ledger,
            content,
            work_id,
            actor_id=actor_id,
            claim_token=claim_token,
            roadmap_path=self.context.roadmap_relative_path,
            expected_milestone=expected_milestone,
            expected_generation=expected_generation,
            expected_claim_generation=expected_claim_generation,
            manifest=manifest,
            now=now,
        )

    def checkpoint(
        self,
        work_id: str,
        *,
        actor: TaskActor,
        claim_token: str,
        checkpoint: TaskCheckpoint,
        now: datetime | str | None = None,
    ) -> TaskRecord:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_ledger, record, event = record_checkpoint(
                ledger,
                content,
                work_id,
                actor=actor,
                claim_token=claim_token,
                checkpoint=checkpoint,
                roadmap_path=self.context.roadmap_relative_path,
                manifest=manifest,
                now=now,
            )
            if (
                self.adapter is not None
                and record.source_reference is not None
                and self.adapter.capabilities().provider_event_order
            ):
                self.adapter.append_event(
                    event, source_reference=record.source_reference
                )
            self.store.save(updated_ledger)
        return record

    def release(
        self,
        work_id: str,
        *,
        actor: TaskActor,
        claim_token: str,
        reason: str = "voluntarily released by owner",
        now: datetime | str | None = None,
    ) -> TaskRecord:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_ledger, record, event = release_claim(
                ledger,
                content,
                work_id,
                actor=actor,
                claim_token=claim_token,
                roadmap_path=self.context.roadmap_relative_path,
                reason=reason,
                manifest=manifest,
                now=now,
            )
            if self.adapter is not None and record.source_reference is not None:
                caps = self.adapter.capabilities()
                if caps.provider_event_order:
                    self.adapter.append_event(
                        event, source_reference=record.source_reference
                    )
                if caps.visible_assignment:
                    self.adapter.sync_assignee(record.source_reference, None)
            self.store.save(updated_ledger)
        return record

    def reclaim(
        self,
        work_id: str,
        *,
        actor: TaskActor,
        observed_generation: int,
        observed_claim_generation: int,
        observed_last_meaningful_action_at: str | None = None,
        inspected_live_jobs: bool = False,
        reason: str = "reclaimed after >= 72h without meaningful action",
        now: datetime | str | None = None,
    ) -> TaskRecord:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_ledger, record, event = reclaim_stale_claim(
                ledger,
                content,
                work_id,
                actor=actor,
                roadmap_path=self.context.roadmap_relative_path,
                observed_generation=observed_generation,
                observed_claim_generation=observed_claim_generation,
                observed_last_meaningful_action_at=observed_last_meaningful_action_at,
                inspected_live_jobs=inspected_live_jobs,
                reason=reason,
                manifest=manifest,
                now=now,
            )
            if self.adapter is not None and record.source_reference is not None:
                caps = self.adapter.capabilities()
                if caps.provider_event_order:
                    self.adapter.append_event(
                        event, source_reference=record.source_reference
                    )
                if caps.visible_assignment:
                    self.adapter.sync_assignee(record.source_reference, None)
            self.store.save(updated_ledger)
        return record

    def complete(
        self,
        work_id: str,
        *,
        actor: TaskActor,
        claim_token: str,
        evidence_refs: Sequence[str],
        now: datetime | str | None = None,
    ) -> TaskRecord:
        with self.store.exclusive_lock():
            content, manifest = self._read_roadmap()
            ledger = self.store.load()
            updated_ledger, updated_roadmap, record, event = complete_task(
                ledger,
                content,
                work_id,
                actor=actor,
                claim_token=claim_token,
                evidence_refs=evidence_refs,
                roadmap_path=self.context.roadmap_relative_path,
                manifest=manifest,
                now=now,
            )
            self._write_roadmap(updated_roadmap)
            if (
                self.adapter is not None
                and record.source_reference is not None
                and self.adapter.capabilities().provider_event_order
            ):
                self.adapter.append_event(
                    event, source_reference=record.source_reference
                )
            self.store.save(updated_ledger)
        return record


__all__ = [
    "CommandRunner",
    "GitHubTaskAdapter",
    "GitLabTaskAdapter",
    "LocalProjectTaskStore",
    "ProjectTaskContext",
    "ProjectTaskService",
    "create_tracker_task_adapter",
    "decode_provider_task_events",
    "encode_provider_task_event",
]
