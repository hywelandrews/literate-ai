"""Read-only, commit-bound planning for a separate upstream shadow repository."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import BinaryIO

    from literate_ai.adapters.builders._process import BoundedProcessResult

from literate_ai._cache_lock import CacheLockError, exclusive_cache_lock
from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.adapters.exclusive_directory import (
    directory_node,
    move_file_between_owned_parents_exclusive,
    publish_directory_between_owned_parents_exclusive,
    publish_directory_exclusive,
)
from literate_ai.adapters.retained_native_file_custody import native_file_digest

from ._parsers import add_shadow_parser
from .errors import CliFailure

_MAX_BRANCHES = 32
_MAX_REF_CHARS = 200
_MAX_PR_BYTES = 256 * 1024
_MAX_BUNDLE_BYTES = 512 * 1024 * 1024
_MAX_FETCH_BYTES = 512 * 1024 * 1024
_MAX_FETCH_SECONDS = 600
_MAX_JOURNAL_EVENTS = 64
_MAX_OPERATIONS = 32
_MAX_OPERATION_INPUTS = 256
_MAX_STAGE_FILES = 8192
_MAX_STAGE_INVENTORY_BYTES = 8 * 1024 * 1024
_MAX_STAGE_FILE_BYTES = 32 * 1024 * 1024
_MAX_STAGE_TOTAL_BYTES = 128 * 1024 * 1024
_MAX_STAGE_SECONDS = 600
_HEX_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_GITHUB_SSH = re.compile(
    r"git@github\.com:([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?\Z"
)
_GITHUB_HTTPS = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?\Z"
)


def _bounded_git(
    root: Path,
    *arguments: str,
    timeout: float,
    stdout_limit: int,
    failure_code: str,
    failure_message: str,
    stderr_limit: int = 4096,
    overflow_code: str | None = None,
    timeout_code: str | None = None,
    launch_code: str | None = None,
    interrupt_guard: Callable[[], None] | None = None,
    environment: dict[str, str] | None = None,
    allow_transport: bool = False,
    stdout_sink: BinaryIO | None = None,
) -> BoundedProcessResult:
    """Own Git's streams and descendants throughout inspection and transfer."""
    from literate_ai.adapters.builders._process import run_bounded_process
    from literate_ai.adapters.builders.python import BuildError

    execution_environment = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("GIT_")
    }
    if allow_transport:
        # Only an explicitly selected network observation/transfer can use the
        # operator's authentication policy. Never inherit object/index/config
        # command injection or trace destinations from the calling process.
        for name in (
            "GIT_ASKPASS",
            "GIT_SSH",
            "GIT_SSH_COMMAND",
            "GIT_SSH_VARIANT",
            "GIT_CONFIG_GLOBAL",
        ):
            if name in os.environ:
                execution_environment[name] = os.environ[name]
    else:
        execution_environment.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_SYSTEM=os.devnull,
            GIT_CONFIG_GLOBAL=os.devnull,
        )
    execution_environment.update(environment or {})
    execution_environment.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_ATTR_NOSYSTEM="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL="ssh:https" if allow_transport else "",
    )
    try:
        return run_bounded_process(
            [
                "git",
                "--no-pager",
                "--no-optional-locks",
                *(("-c", "core.longpaths=true") if os.name == "nt" else ()),
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "core.attributesFile=" + os.devnull,
                "-c",
                "maintenance.auto=false",
                "-c",
                "gc.auto=0",
                "-C",
                str(root),
                *arguments,
            ],
            cwd=None,
            environment=execution_environment,
            timeout_seconds=timeout,
            stdout_limit_bytes=max(1, stdout_limit),
            stderr_limit_bytes=stderr_limit,
            error_prefix="shadow.command",
            interrupt_guard=interrupt_guard,
            terminate_descendants=True,
            trace=False,
            stdout_sink=stdout_sink,
        )
    except BuildError as exc:
        code = failure_code
        if exc.code == "shadow.command_output_limit" and overflow_code:
            code = overflow_code
        elif exc.code == "shadow.command_timeout" and timeout_code:
            code = timeout_code
        elif exc.code == "shadow.command_launch_failed" and launch_code:
            code = launch_code
        raise CliFailure(code, failure_message) from exc


def _git(
    root: Path,
    *arguments: str,
    timeout: int = 10,
    environment: dict[str, str] | None = None,
    max_output: int = 4096,
    allow_transport: bool = False,
) -> str:
    result = _bounded_git(
        root,
        *arguments,
        timeout=timeout,
        stdout_limit=max_output,
        stderr_limit=min(max_output, 4096),
        failure_code="shadow.git_unavailable",
        overflow_code="shadow.git_unbounded",
        failure_message="Git inspection did not complete within its bounds",
        environment=environment,
        allow_transport=allow_transport,
    )
    if result.returncode:
        raise CliFailure(
            "shadow.git_invalid", "Git could not resolve the requested upstream state"
        )
    try:
        output = result.stdout.decode("utf-8")
    except UnicodeError as exc:
        raise CliFailure(
            "shadow.git_unavailable", "Git inspection did not return UTF-8 output"
        ) from exc
    return output.strip()


def _forge_identity(remote: str) -> dict[str, str]:
    match = _GITHUB_SSH.fullmatch(remote) or _GITHUB_HTTPS.fullmatch(remote)
    if match is None or any(part in {".", ".."} for part in match.groups()):
        raise CliFailure(
            "shadow.forge_unsupported",
            "The upstream origin must be a credential-free GitHub SSH "
            "or HTTPS repository URL",
        )
    owner, repository = match.groups()
    return {"host": "github.com", "owner": owner, "repository": repository}


def _branch_commit(root: Path, branch: str) -> str:
    if not branch or len(branch) > _MAX_REF_CHARS or branch.startswith("-"):
        raise CliFailure(
            "shadow.branch_invalid",
            "The branch name is empty or outside its finite bound",
        )
    _git(root, "check-ref-format", "--branch", branch)
    commit = _git(root, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}")
    if _HEX_COMMIT.fullmatch(commit) is None:
        raise CliFailure(
            "shadow.object_invalid", "The selected branch did not resolve to one commit"
        )
    return commit


def _upstream_root(value: str) -> Path:
    source = Path(value).expanduser()
    if source.is_symlink() or not source.is_dir():
        raise CliFailure(
            "shadow.upstream_invalid",
            "The upstream must be a real repository directory",
        )
    upstream = source.resolve(strict=True)
    if (
        Path(_git(upstream, "rev-parse", "--show-toplevel")).resolve(strict=True)
        != upstream
    ):
        raise CliFailure(
            "shadow.upstream_invalid", "Select the upstream repository root"
        )
    return upstream


def _plan_identity(body: dict[str, object]) -> dict[str, object]:
    encoded = json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    body["plan_identity"] = "sha256:" + hashlib.sha256(encoded).hexdigest()
    return body


def plan_shadow(
    args: argparse.Namespace, *, allow_existing: bool = False
) -> dict[str, object]:
    upstream = _upstream_root(args.upstream)
    destination = Path(args.shadow).expanduser()
    if destination.is_symlink() or (destination.exists() and not allow_existing):
        raise CliFailure(
            "shadow.destination_exists", "The shadow destination must not exist"
        )
    shadow = destination.resolve(strict=False)
    if shadow == upstream or upstream in shadow.parents or shadow in upstream.parents:
        raise CliFailure(
            "shadow.destination_unsafe",
            "The shadow and upstream must be separate trees",
        )
    if args.branch and len(args.branch) > _MAX_BRANCHES:
        raise CliFailure("shadow.branches_unbounded", "Too many selected branches")
    branches = args.branch or ["main"]
    if len(set(branches)) != len(branches):
        raise CliFailure("shadow.branch_duplicate", "A selected branch is repeated")
    forge = _forge_identity(
        _git(upstream, "config", "--local", "--get", "remote.origin.url")
    )
    selected = [
        {"ref": f"refs/heads/{branch}", "commit": _branch_commit(upstream, branch)}
        for branch in branches
    ]
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-create-plan@1",
        "upstream": str(upstream),
        "forge": forge,
        "shadow": str(shadow),
        "branches": selected,
        "effect": "read-only; no shadow repository was created",
    }
    return _plan_identity(body)


def _github_pr(forge: dict[str, str], number: int) -> dict[str, object]:
    from literate_ai.adapters.builders._process import run_bounded_process
    from literate_ai.adapters.builders.python import BuildError

    route = f"repos/{forge['owner']}/{forge['repository']}/pulls/{number}"
    try:
        result = run_bounded_process(
            ["gh", "api", "--hostname", forge["host"], "--method", "GET", route],
            cwd=None,
            environment={**os.environ, "GH_PROMPT_DISABLED": "1"},
            timeout_seconds=15,
            stdout_limit_bytes=_MAX_PR_BYTES,
            stderr_limit_bytes=4096,
            error_prefix="shadow.forge",
            terminate_descendants=True,
            trace=False,
        )
    except BuildError as exc:
        raise CliFailure(
            "shadow.forge_unavailable", "Forge PR inspection did not complete"
        ) from exc
    if result.returncode:
        raise CliFailure(
            "shadow.forge_unavailable",
            "Forge PR inspection failed or exceeded its bound",
        )
    try:
        value = json.loads(result.stdout)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.forge_invalid", "Forge PR response was not valid JSON"
        ) from exc
    if not isinstance(value, dict):
        raise CliFailure("shadow.forge_invalid", "Forge PR response was not an object")
    return value


def plan_shadow_pr(args: argparse.Namespace) -> dict[str, object]:
    if args.number <= 0 or args.number > 10_000_000:
        raise CliFailure(
            "shadow.pr_number_invalid", "PR number is outside its finite bound"
        )
    shadow_state = (
        status_shadow(argparse.Namespace(shadow=args.shadow))
        if args.shadow is not None
        else None
    )
    registry = (
        json.loads(
            _bounded_file(
                Path(str(shadow_state["shadow"]))
                / ".literate-shadow"
                / "registry.json",
                64 * 1024,
            )
        )
        if shadow_state is not None
        else None
    )
    upstream = _upstream_root(str(registry["upstream"]) if registry else args.upstream)
    forge = _forge_identity(
        _git(upstream, "config", "--local", "--get", "remote.origin.url")
    )
    if registry is not None and forge != registry["forge"]:
        raise CliFailure("shadow.forge_changed", "Upstream forge identity changed")
    pr = _github_pr(forge, args.number)
    try:
        base, head = pr["base"], pr["head"]
        base_repo, head_repo = base["repo"]["full_name"], head["repo"]["full_name"]
        base_ref, head_ref = base["ref"], head["ref"]
        base_commit, head_commit = base["sha"], head["sha"]
        pr_id, number, state = pr["id"], pr["number"], pr["state"]
    except (KeyError, TypeError) as exc:
        raise CliFailure(
            "shadow.forge_invalid", "Forge PR identity is incomplete"
        ) from exc
    if (
        state != "open"
        or isinstance(number, bool)
        or number != args.number
        or isinstance(pr_id, bool)
        or not isinstance(pr_id, int)
        or pr_id <= 0
        or not isinstance(base_repo, str)
        or base_repo.casefold() != f"{forge['owner']}/{forge['repository']}".casefold()
        or not isinstance(head_repo, str)
        or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", head_repo)
        or not isinstance(base_commit, str)
        or not isinstance(head_commit, str)
        or not _HEX_COMMIT.fullmatch(base_commit)
        or not _HEX_COMMIT.fullmatch(head_commit)
        or not isinstance(base_ref, str)
        or len(base_ref) > _MAX_REF_CHARS
        or not isinstance(head_ref, str)
        or len(head_ref) > _MAX_REF_CHARS
    ):
        raise CliFailure(
            "shadow.forge_invalid", "Forge PR identity is invalid or closed"
        )
    _git(upstream, "check-ref-format", "--branch", base_ref)
    if shadow_state is None:
        if _branch_commit(upstream, base_ref) != base_commit:
            raise CliFailure(
                "shadow.pr_base_stale",
                "Local target branch differs from the current PR base",
            )
    else:
        selected = {item["ref"]: item["commit"] for item in shadow_state["branches"]}
        target_ref = f"refs/heads/{base_ref}"
        if target_ref not in selected or selected[target_ref] != base_commit:
            raise CliFailure(
                "shadow.pr_base_stale",
                "Shadow target branch differs from the current PR base",
            )
        remote = _remote_heads(upstream, [target_ref])
        if remote.get(target_ref) != base_commit:
            raise CliFailure(
                "shadow.pr_base_stale",
                "Remote target branch changed during PR planning",
            )
    try:
        head_available = _git(upstream, "cat-file", "-t", head_commit) == "commit"
    except CliFailure as exc:
        if exc.code != "shadow.git_invalid":
            raise
        head_available = False
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-pr-plan@1",
        "upstream": str(upstream),
        "forge": forge,
        "pull_request": {
            "id": pr_id,
            "number": number,
            "base_ref": f"refs/heads/{base_ref}",
            "base_commit": base_commit,
            "head_repository": head_repo,
            "head_ref": head_ref,
            "head_commit": head_commit,
            "head_object_available": head_available,
        },
        "effect": "read-only; no PR lane was created or qualified",
    }
    if shadow_state is not None:
        body["shadow"] = shadow_state["shadow"]
        body["shadow_commit"] = shadow_state["shadow_commit"]
        body["source_bundle_identity"] = shadow_state["source_bundle_identity"]
    return _plan_identity(body)


def _pr_lane_result(lane: Path, plan: dict[str, object]) -> dict[str, object]:
    if lane.is_symlink() or not lane.is_dir():
        raise CliFailure("shadow.pr_lane_invalid", "PR lane is missing or unsafe")
    if {item.name for item in lane.iterdir()} != {
        "remote.git",
        "empty-hooks",
        "source.bundle",
        "lane.json",
    }:
        raise CliFailure("shadow.pr_lane_invalid", "PR lane inventory changed")
    try:
        metadata = json.loads(_bounded_file(lane / "lane.json", 64 * 1024))
    except (CliFailure, UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.pr_lane_invalid", "PR lane metadata is invalid"
        ) from exc
    bundle = lane / "source.bundle"
    hooks = lane / "empty-hooks"
    repository = lane / "remote.git"
    lane_bytes = 0

    def refuse_unreadable(error: OSError) -> None:
        raise CliFailure("shadow.pr_lane_invalid", "PR lane cannot be read") from error

    for current, directories, files in os.walk(lane, onerror=refuse_unreadable):
        for name in (*directories, *files):
            entry = Path(current) / name
            try:
                node = entry.lstat()
            except OSError as exc:
                raise CliFailure(
                    "shadow.pr_lane_invalid", "PR lane entry cannot be read"
                ) from exc
            if stat_is_link_or_reparse(node):
                raise CliFailure("shadow.pr_lane_invalid", "PR lane contains a link")
            if name in files:
                lane_bytes += node.st_size
                if lane_bytes > _MAX_FETCH_BYTES + _MAX_BUNDLE_BYTES:
                    raise CliFailure(
                        "shadow.pr_lane_invalid", "PR lane exceeds its byte bound"
                    )
    if (
        not isinstance(metadata, dict)
        or metadata.get("schema") != "literate-ai/shadow-pr-lane@1"
        or metadata.get("plan") != plan
        or hooks.is_symlink()
        or not hooks.is_dir()
        or tuple(hooks.iterdir())
        or repository.is_symlink()
        or not repository.is_dir()
        or bundle.is_symlink()
        or not bundle.is_file()
        or bundle.stat().st_size > _MAX_BUNDLE_BYTES
        or _git(repository, "rev-parse", "--is-bare-repository") != "true"
    ):
        raise CliFailure("shadow.pr_lane_invalid", "PR lane custody is invalid")
    digest = _bounded_bundle_digest(bundle, "shadow.pr_lane_invalid")
    if metadata.get("bundle_identity") != f"sha256:{digest}":
        raise CliFailure("shadow.pr_lane_invalid", "PR lane bundle changed")
    pr = plan["pull_request"]
    expected = {
        str(pr["base_ref"]): str(pr["base_commit"]),
        f"refs/pull/{pr['number']}/head": str(pr["head_commit"]),
    }
    observed = {}
    for line in _git(repository, "bundle", "list-heads", str(bundle)).splitlines():
        commit, separator, ref = line.partition(" ")
        if not separator or ref in observed:
            raise CliFailure("shadow.pr_lane_invalid", "PR lane bundle heads changed")
        observed[ref] = commit
    if observed != expected:
        raise CliFailure("shadow.pr_lane_invalid", "PR lane bundle heads changed")
    _git(repository, "bundle", "verify", str(bundle), timeout=90)
    for ref, commit in expected.items():
        if _git(repository, "rev-parse", "--verify", f"{ref}^{{commit}}") != commit:
            raise CliFailure("shadow.pr_lane_invalid", "PR lane refs changed")
    return {
        "schema": "literate-ai/shadow-pr-capture-result@1",
        "lane": str(lane),
        "plan_identity": plan["plan_identity"],
        "shadow_commit": plan["shadow_commit"],
        "bundle_identity": f"sha256:{digest}",
        "pull_request": pr,
        "qualification": "unqualified",
    }


def capture_shadow_pr(args: argparse.Namespace) -> dict[str, object]:
    """Custody an exact PR base/head in an isolated, unqualified bare Git lane."""
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required", "PR capture requires --acknowledge"
        )
    plan = plan_shadow_pr(args)
    if plan["plan_identity"] != args.expect_plan:
        raise CliFailure("shadow.plan_stale", "PR differs from the reviewed plan")
    shadow = Path(str(plan["shadow"]))
    git_dir = shadow / ".git"
    directory_node(git_dir)
    owner = git_dir / "literate-shadow"
    if owner.is_symlink():
        raise CliFailure("shadow.pr_lane_invalid", "PR lane owner is unsafe")
    if not owner.exists():
        owner.mkdir(mode=0o700)
    directory_node(owner)
    lanes = owner / "pr-lanes"
    if lanes.is_symlink():
        raise CliFailure("shadow.pr_lane_invalid", "PR lane parent is unsafe")
    if not lanes.exists():
        lanes.mkdir(mode=0o700)
    directory_node(lanes)
    lane = lanes / str(plan["plan_identity"])[7:]
    try:
        with exclusive_cache_lock(
            git_dir / "literate-shadow.lock", timeout_seconds=1.0
        ):
            if lane.exists() or lane.is_symlink():
                result = _pr_lane_result(lane, plan)
                result["idempotent"] = True
                return result
            existing_lanes = sum(
                1 for item in lanes.iterdir() if not item.name.startswith(".")
            )
            if existing_lanes >= 256:
                raise CliFailure(
                    "shadow.pr_lane_unbounded",
                    "PR lane bucket reached maximum of 256 captured lanes",
                )
            pr = plan["pull_request"]
            selected = [
                {"ref": pr["base_ref"], "commit": pr["base_commit"]},
                {"ref": f"refs/pull/{pr['number']}/head", "commit": pr["head_commit"]},
            ]
            with tempfile.TemporaryDirectory(
                prefix=".pr-lane-", dir=lanes
            ) as temporary:
                stage = Path(temporary) / "lane"
                stage.mkdir(mode=0o700)
                repository = _fetch_selected_refs(
                    Path(str(plan["upstream"])), stage, selected, plan["forge"]
                )
                bundle = stage / "source.bundle"
                refs = [str(item["ref"]) for item in selected]
                _create_bounded_bundle(repository, bundle, refs)
                _git(repository, "bundle", "verify", str(bundle), timeout=90)
                digest = _bounded_bundle_digest(bundle)
                (stage / "lane.json").write_bytes(
                    _json_bytes(
                        {
                            "schema": "literate-ai/shadow-pr-lane@1",
                            "plan": plan,
                            "bundle_identity": f"sha256:{digest}",
                        }
                    )
                )
                if plan_shadow_pr(args)["plan_identity"] != args.expect_plan:
                    raise CliFailure("shadow.plan_stale", "PR changed during capture")
                _pr_lane_result(stage, plan)
                try:
                    publish_directory_between_owned_parents_exclusive(
                        stage,
                        lane,
                        expected_source=directory_node(stage),
                        expected_source_parent=directory_node(Path(temporary)),
                        expected_destination_parent=directory_node(lanes),
                    )
                except FileExistsError as exc:
                    raise CliFailure(
                        "shadow.pr_lane_exists", "PR lane appeared during capture"
                    ) from exc
                except CliFailure:
                    raise
                except (OSError, ValueError) as exc:
                    raise CliFailure(
                        "shadow.pr_lane_publish_failed", "PR lane publication failed"
                    ) from exc
    except CacheLockError as exc:
        raise CliFailure(
            "shadow.pending_conflict", "Shadow write ownership is unavailable"
        ) from exc
    return _pr_lane_result(lane, plan)


def status_shadow_pr(args: argparse.Namespace) -> dict[str, object]:
    """Reverify saved PR source custody without requiring the PR to stay open."""
    state = status_shadow(args)
    identity = args.plan_identity
    if not isinstance(identity, str) or not re.fullmatch(
        r"sha256:[0-9a-f]{64}", identity
    ):
        raise CliFailure("shadow.plan_invalid", "PR plan identity is invalid")
    shadow = Path(str(state["shadow"]))
    lane = shadow / ".git" / "literate-shadow" / "pr-lanes" / identity[7:]
    if lane.is_symlink() or not lane.is_dir():
        raise CliFailure("shadow.pr_lane_invalid", "PR lane is missing or unsafe")
    try:
        metadata = json.loads(_bounded_file(lane / "lane.json", 64 * 1024))
    except (CliFailure, UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.pr_lane_invalid", "PR lane metadata is invalid"
        ) from exc
    plan = metadata.get("plan") if isinstance(metadata, dict) else None
    if (
        not isinstance(plan, dict)
        or plan.get("schema") != "literate-ai/shadow-pr-plan@1"
        or plan.get("plan_identity") != identity
        or plan.get("shadow") != str(shadow)
        or not isinstance(plan.get("pull_request"), dict)
    ):
        raise CliFailure("shadow.pr_lane_invalid", "PR lane plan is invalid")
    unsigned = {key: value for key, value in plan.items() if key != "plan_identity"}
    if _plan_identity(unsigned)["plan_identity"] != identity:
        raise CliFailure("shadow.pr_lane_invalid", "PR lane plan identity changed")
    snapshot = plan.get("shadow_commit")
    if not isinstance(snapshot, str) or not _HEX_COMMIT.fullmatch(snapshot):
        raise CliFailure("shadow.pr_lane_invalid", "PR lane shadow commit is invalid")
    try:
        _git(
            shadow, "merge-base", "--is-ancestor", snapshot, str(state["shadow_commit"])
        )
        registry_object = f"{snapshot}:.literate-shadow/registry.json"
        registry_size = int(_git(shadow, "cat-file", "-s", registry_object))
        if registry_size <= 0 or registry_size > 64 * 1024:
            raise CliFailure("shadow.pr_lane_invalid", "PR lane registry is unbounded")
        historical_registry = json.loads(
            _git(shadow, "show", registry_object, max_output=64 * 1024)
        )
    except (CliFailure, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.pr_lane_invalid", "PR lane shadow snapshot is unavailable"
        ) from exc
    pr = plan["pull_request"]
    historical_branches = (
        historical_registry.get("branches")
        if isinstance(historical_registry, dict)
        else None
    )
    if (
        not isinstance(historical_registry, dict)
        or historical_registry.get("schema") != "literate-ai/shadow-registry@1"
        or historical_registry.get("qualification") != "unqualified"
        or historical_registry.get("upstream") != plan.get("upstream")
        or historical_registry.get("forge") != plan.get("forge")
        or historical_registry.get("source_bundle_identity")
        != plan.get("source_bundle_identity")
        or not isinstance(historical_branches, list)
        or not all(isinstance(item, dict) for item in historical_branches)
        or not isinstance(pr.get("base_ref"), str)
        or not isinstance(pr.get("base_commit"), str)
        or {item.get("ref"): item.get("commit") for item in historical_branches}.get(
            pr["base_ref"]
        )
        != pr["base_commit"]
    ):
        raise CliFailure("shadow.pr_lane_invalid", "PR lane shadow snapshot disagrees")
    try:
        captured = _pr_lane_result(lane, plan)
    except (KeyError, TypeError, ValueError) as exc:
        raise CliFailure(
            "shadow.pr_lane_invalid", "PR lane plan is incomplete"
        ) from exc
    snapshot_current = (
        captured["shadow_commit"] == state["shadow_commit"]
        and plan.get("source_bundle_identity") == state["source_bundle_identity"]
    )
    return {
        "schema": "literate-ai/shadow-pr-status@1",
        "lane": str(lane),
        "plan_identity": identity,
        "pull_request": captured["pull_request"],
        "bundle_identity": captured["bundle_identity"],
        "shadow_snapshot_current": snapshot_current,
        "shadow_upstream_current": state["upstream_current"],
        "qualification": "unqualified",
        "effect": "read-only; current PR state and execution were not checked",
    }


def _operation_path(value: object, *, allow_root: bool = False) -> str:
    if value == "." and allow_root:
        return "."
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 512
        or value.startswith("-")
        or "\\" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise CliFailure("shadow.operation_invalid", "Operation path is unsafe")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise CliFailure("shadow.operation_invalid", "Operation path is unsafe")
    return value


def _operation_input(repository: Path, commit: str, path: str) -> dict[str, str]:
    observed = _git(
        repository,
        "--literal-pathspecs",
        "ls-tree",
        "-z",
        "--full-tree",
        commit,
        "--",
        path,
    )
    if not observed:
        return {"path": path, "state": "missing"}
    entry = observed.removesuffix("\x00")
    header, separator, observed_path = entry.partition("\t")
    fields = header.split(" ")
    if (
        not separator
        or observed_path != path
        or len(fields) != 3
        or (fields[0], fields[1])
        not in {
            ("100644", "blob"),
            ("100755", "blob"),
            ("120000", "blob"),
            ("040000", "tree"),
            ("160000", "commit"),
        }
        or not _HEX_COMMIT.fullmatch(fields[2])
    ):
        raise CliFailure("shadow.operation_invalid", "Git input inventory is invalid")
    return {
        "path": path,
        "state": (
            "link"
            if fields[0] == "120000"
            else "submodule"
            if fields[0] == "160000"
            else "bound"
        ),
        "mode": fields[0],
        "object": fields[2],
    }


def plan_shadow_pr_operations(args: argparse.Namespace) -> dict[str, object]:
    """Bind declared upstream operations to captured PR objects without executing."""
    lane_status = status_shadow_pr(args)
    lane = Path(str(lane_status["lane"]))
    try:
        selected = Path(args.manifest).expanduser()
        # The operator selects this external parent as a root; normalize its
        # aliases without following the leaf or relaxing owned metadata custody.
        manifest_file = selected.parent.resolve(strict=True) / selected.name
        manifest_bytes = _bounded_file(manifest_file, 64 * 1024)
        manifest = json.loads(manifest_bytes)
    except (
        CliFailure,
        OSError,
        RuntimeError,
        UnicodeError,
        json.JSONDecodeError,
    ) as exc:
        raise CliFailure(
            "shadow.operation_invalid", "Operation declarations are unavailable"
        ) from exc
    operations = manifest.get("operations") if isinstance(manifest, dict) else None
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"schema", "pr_plan_identity", "operations"}
        or manifest.get("schema") != "literate-ai/shadow-operation-declarations@1"
        or manifest.get("pr_plan_identity") != args.plan_identity
        or not isinstance(operations, list)
        or not 1 <= len(operations) <= _MAX_OPERATIONS
    ):
        raise CliFailure(
            "shadow.operation_invalid", "Operation declarations are invalid"
        )
    repository = lane / "remote.git"
    lane_metadata = _bounded_file(lane / "lane.json", 64 * 1024)
    try:
        captured_plan = json.loads(lane_metadata)["plan"]
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure("shadow.operation_invalid", "PR lane plan changed") from exc
    if (
        not isinstance(captured_plan, dict)
        or captured_plan.get("plan_identity") != args.plan_identity
    ):
        raise CliFailure("shadow.operation_invalid", "PR lane plan changed")
    head = lane_status["pull_request"]["head_commit"]
    source_stage: dict[str, object] | None = None
    if args.source_stage:
        staged = status_shadow_pr_source(
            argparse.Namespace(
                shadow=args.shadow,
                plan_identity=args.plan_identity,
                destination=args.source_stage,
            )
        )
        if staged["head_commit"] != head:
            raise CliFailure(
                "shadow.operation_invalid", "Staged source differs from the PR head"
            )
        source_stage = {
            "destination": staged["destination"],
            "plan_identity": staged["plan_identity"],
            "head_commit": staged["head_commit"],
            "inventory_identity": staged["inventory_identity"],
        }
    currentness_gaps = ["current-pr-unverified"]
    current_pr_current: bool | None = None
    if args.check_forge:
        try:
            live = plan_shadow_pr(
                argparse.Namespace(
                    shadow=args.shadow,
                    upstream=None,
                    number=captured_plan["pull_request"]["number"],
                )
            )
        except CliFailure as exc:
            currentness_gaps = [
                "current-pr-unavailable"
                if exc.code == "shadow.forge_unavailable"
                else "current-pr-stale-or-invalid"
            ]
        else:
            captured_pr = dict(captured_plan["pull_request"])
            live_pr = dict(live["pull_request"])
            captured_pr.pop("head_object_available", None)
            live_pr.pop("head_object_available", None)
            current_pr_current = (
                captured_pr == live_pr
                and captured_plan["shadow_commit"] == live["shadow_commit"]
                and captured_plan["source_bundle_identity"]
                == live["source_bundle_identity"]
            )
            currentness_gaps = [] if current_pr_current else ["current-pr-changed"]
    if not lane_status["shadow_snapshot_current"]:
        currentness_gaps.append("shadow-snapshot-stale")
    if not lane_status["shadow_upstream_current"]:
        currentness_gaps.append("shadow-upstream-stale-or-unknown")
    planned: list[dict[str, object]] = []
    names: set[str] = set()
    input_count = 0
    for operation in operations:
        if not isinstance(operation, dict) or set(operation) != {
            "id",
            "kind",
            "argv",
            "cwd",
            "source_inputs",
            "dependency_inputs",
            "tool_requirements",
            "outputs",
            "acceptance_oracle",
            "shadow_stage",
        }:
            raise CliFailure("shadow.operation_invalid", "Operation fields are invalid")
        name = operation["id"]
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name)
            or name in names
            or not isinstance(operation["kind"], str)
            or operation["kind"]
            not in {"build", "test", "execute", "accept", "package", "other"}
        ):
            raise CliFailure(
                "shadow.operation_invalid", "Operation identity is invalid"
            )
        names.add(name)
        argv = operation["argv"]
        if (
            not isinstance(argv, list)
            or not 1 <= len(argv) <= 128
            or any(
                not isinstance(part, str)
                or not part
                or len(part) > 1024
                or "\x00" in part
                for part in argv
            )
        ):
            raise CliFailure("shadow.operation_invalid", "Operation command is invalid")
        cwd = _operation_path(operation["cwd"], allow_root=True)
        cwd_input = (
            {
                "path": ".",
                "state": "bound",
                "mode": "040000",
                "object": _git(repository, "rev-parse", f"{head}^{{tree}}"),
            }
            if cwd == "."
            else _operation_input(repository, head, cwd)
        )
        inputs: dict[str, list[dict[str, str]]] = {}
        for field in ("source_inputs", "dependency_inputs"):
            values = operation[field]
            if not isinstance(values, list) or len(values) > 128:
                raise CliFailure(
                    "shadow.operation_invalid", "Operation inputs are unbounded"
                )
            input_count += len(values)
            if input_count > _MAX_OPERATION_INPUTS:
                raise CliFailure(
                    "shadow.operation_invalid", "Operation input total is unbounded"
                )
            paths = [_operation_path(value) for value in values]
            if len(set(paths)) != len(paths):
                raise CliFailure(
                    "shadow.operation_invalid", "Operation input is repeated"
                )
            inputs[field] = [_operation_input(repository, head, path) for path in paths]
        for field in ("tool_requirements", "outputs"):
            values = operation[field]
            if not isinstance(values, list) or len(values) > 128:
                raise CliFailure(
                    "shadow.operation_invalid", "Operation declaration is unbounded"
                )
            if field == "outputs":
                for value in values:
                    _operation_path(value)
            elif any(
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}", value)
                for value in values
            ):
                raise CliFailure(
                    "shadow.operation_invalid", "Operation tool is invalid"
                )
            if len(set(values)) != len(values):
                raise CliFailure(
                    "shadow.operation_invalid", "Operation entry is repeated"
                )
        oracle = operation["acceptance_oracle"]
        stage = operation["shadow_stage"]
        if (
            not isinstance(oracle, str)
            or len(oracle) > 512
            or any(ord(character) < 32 for character in oracle)
            or not isinstance(stage, str)
            or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", stage)
        ):
            raise CliFailure("shadow.operation_invalid", "Operation mapping is invalid")
        gaps = list(currentness_gaps)
        if cwd_input["state"] != "bound" or cwd_input.get("mode") != "040000":
            gaps.append("working-directory-unbound")
        if not inputs["source_inputs"]:
            gaps.append("source-inputs-unbound")
        if any(item["state"] != "bound" for group in inputs.values() for item in group):
            gaps.append("input-missing-or-unsafe")
        if not operation["tool_requirements"]:
            gaps.append("tool-requirements-unbound")
        if not operation["outputs"]:
            gaps.append("outputs-unbound")
        if not oracle:
            gaps.append("acceptance-oracle-unbound")
        if stage != "retained-harness":
            gaps.append("shadow-stage-unsupported")
        else:
            gaps.append("retained-projection-unavailable")
        gaps.append("tool-and-worker-capability-unverified")
        gaps.append("isolated-execution-and-acceptance-unproven")
        planned.append(
            {
                "id": name,
                "kind": operation["kind"],
                "argv": argv,
                "cwd": cwd_input,
                "inputs": inputs,
                "tool_requirements": operation["tool_requirements"],
                "outputs": operation["outputs"],
                "acceptance_oracle": oracle,
                "shadow_stage": stage,
                "gaps": gaps,
            }
        )
    if (
        _bounded_file(lane / "lane.json", 64 * 1024) != lane_metadata
        or status_shadow_pr(args) != lane_status
    ):
        raise CliFailure("shadow.operation_invalid", "PR lane changed during planning")
    if source_stage is not None:
        reopened = status_shadow_pr_source(
            argparse.Namespace(
                shadow=args.shadow,
                plan_identity=args.plan_identity,
                destination=args.source_stage,
            )
        )
        if any(reopened[key] != value for key, value in source_stage.items()):
            raise CliFailure(
                "shadow.operation_invalid", "Staged source changed during planning"
            )
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-pr-operation-plan@1",
        "pr_plan_identity": args.plan_identity,
        "shadow_commit": captured_plan["shadow_commit"],
        "source_bundle_identity": captured_plan["source_bundle_identity"],
        "pull_request": lane_status["pull_request"],
        "head_commit": head,
        "shadow_snapshot_current": lane_status["shadow_snapshot_current"],
        "shadow_upstream_current": lane_status["shadow_upstream_current"],
        "current_pr_current": current_pr_current,
        "manifest_identity": "sha256:" + hashlib.sha256(manifest_bytes).hexdigest(),
        "operations": planned,
        "qualification": "unqualified",
        "effect": "read-only; no source was executed or operation admitted",
    }
    if source_stage is not None:
        body["source_stage"] = source_stage
    return _plan_identity(body)


def _pr_source_entries(
    repository: Path, head: str
) -> tuple[list[dict[str, object]], str]:
    """Inventory exact regular Git blobs; never invoke checkout or archive filters."""
    process = _bounded_git(
        repository,
        "ls-tree",
        "--long",
        "-r",
        "-z",
        "--full-tree",
        head,
        timeout=30,
        stdout_limit=_MAX_STAGE_INVENTORY_BYTES,
        failure_code="shadow.stage_unavailable",
        overflow_code="shadow.stage_unbounded",
        failure_message="PR Git tree inventory failed or exceeded its bounds",
    )
    if process.returncode or len(process.stdout) > _MAX_STAGE_INVENTORY_BYTES:
        raise CliFailure(
            "shadow.stage_unbounded",
            "PR Git tree inventory is unavailable or unbounded",
        )
    if process.stdout and not process.stdout.endswith(b"\x00"):
        raise CliFailure("shadow.stage_invalid", "PR Git tree inventory is invalid")
    entries: list[dict[str, object]] = []
    total = 0
    names: dict[tuple[str, str], str] = {}
    for record in process.stdout[:-1].split(b"\x00"):
        if len(entries) >= _MAX_STAGE_FILES:
            raise CliFailure("shadow.stage_unbounded", "PR source has too many files")
        header, separator, raw_path = record.partition(b"\t")
        fields = header.split()
        if not separator or len(fields) != 4:
            raise CliFailure("shadow.stage_invalid", "PR Git tree entry is invalid")
        mode, kind, raw_oid, raw_size = fields
        if mode not in {b"100644", b"100755"} or kind != b"blob":
            raise CliFailure(
                "shadow.stage_unsupported",
                "PR source contains a link, submodule or unsupported mode",
            )
        try:
            path = _operation_path(raw_path.decode("utf-8"))
            oid = raw_oid.decode("ascii")
            size = int(raw_size)
        except (UnicodeError, ValueError) as exc:
            raise CliFailure(
                "shadow.stage_invalid", "PR source entry is invalid"
            ) from exc
        if (
            not _HEX_COMMIT.fullmatch(oid)
            or size < 0
            or size > _MAX_STAGE_FILE_BYTES
            or total + size > _MAX_STAGE_TOTAL_BYTES
        ):
            raise CliFailure(
                "shadow.stage_unbounded", "PR source object exceeds its bound"
            )
        parent = ""
        for part in path.split("/"):
            if (
                part.casefold() == ".git"
                or part.endswith((" ", "."))
                or re.fullmatch(
                    r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part
                )
                or any(char in '<>:"|?*' for char in part)
            ):
                raise CliFailure(
                    "shadow.stage_unsupported", "PR source path is not portable"
                )
            key = (parent, unicodedata.normalize("NFC", part.casefold()))
            if key in names and names[key] != part:
                raise CliFailure("shadow.stage_unsupported", "PR source paths collide")
            names[key] = part
            parent = parent + "/" + part
        entries.append(
            {"path": path, "mode": mode.decode(), "object": oid, "bytes": size}
        )
        total += size
    digest = hashlib.sha256(_json_bytes(entries)).hexdigest()
    return entries, "sha256:" + digest


def _pr_source_blob(repository: Path, oid: str, size: int, *, timeout: int) -> bytes:
    result = _bounded_git(
        repository,
        "cat-file",
        "blob",
        oid,
        timeout=timeout,
        stdout_limit=size,
        failure_code="shadow.stage_unavailable",
        overflow_code="shadow.stage_invalid",
        failure_message="PR source object could not be read within its bounds",
    )
    blob = result.stdout
    algorithm = hashlib.sha256 if len(oid) == 64 else hashlib.sha1
    if (
        result.returncode
        or len(blob) != size
        or algorithm(b"blob " + str(size).encode() + b"\x00" + blob).hexdigest() != oid
    ):
        raise CliFailure(
            "shadow.stage_invalid", "PR source object changed or is invalid"
        )
    return blob


def _verify_pr_source_files_unchecked(
    source: Path, entries: list[dict[str, object]]
) -> None:
    """Rehash the published bytes and refuse links or foreign entries."""
    if source.is_symlink() or not source.is_dir():
        raise CliFailure(
            "shadow.stage_invalid", "PR source directory is missing or unsafe"
        )
    expected_files = {str(entry["path"]): entry for entry in entries}
    expected_dirs = {"."}
    for path in expected_files:
        parts = path.split("/")
        expected_dirs.update("/".join(parts[:index]) for index in range(1, len(parts)))
    observed_files: set[str] = set()
    observed_dirs: set[str] = set()
    deadline = time.monotonic() + _MAX_STAGE_SECONDS

    def refuse_walk_error(error: OSError) -> None:
        raise error

    for directory, directories, files in os.walk(
        source, followlinks=False, onerror=refuse_walk_error
    ):
        if time.monotonic() >= deadline:
            raise CliFailure("shadow.stage_timeout", "PR source verification timed out")
        root = Path(directory)
        relative_dir = root.relative_to(source).as_posix()
        if relative_dir not in expected_dirs or root.is_symlink():
            raise CliFailure(
                "shadow.stage_invalid", "PR source contains a foreign directory"
            )
        observed_dirs.add(relative_dir)
        for name in directories:
            child = root / name
            node = child.lstat()
            if stat_is_link_or_reparse(node) or not stat.S_ISDIR(node.st_mode):
                raise CliFailure(
                    "shadow.stage_invalid", "PR source contains an unsafe directory"
                )
        for name in files:
            target = root / name
            path = target.relative_to(source).as_posix()
            entry = expected_files.get(path)
            node = target.lstat()
            if (
                entry is None
                or stat_is_link_or_reparse(node)
                or not stat.S_ISREG(node.st_mode)
                or node.st_size != entry["bytes"]
                or (
                    os.name != "nt"
                    and stat.S_IMODE(node.st_mode)
                    != (0o700 if entry["mode"] == "100755" else 0o600)
                )
            ):
                raise CliFailure(
                    "shadow.stage_invalid",
                    "PR source contains a foreign, changed or unsafe file",
                )
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(target, flags)
            algorithm = (
                hashlib.sha256 if len(str(entry["object"])) == 64 else hashlib.sha1
            )
            digest = algorithm(b"blob " + str(node.st_size).encode() + b"\x00")
            with os.fdopen(descriptor, "rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    if time.monotonic() >= deadline:
                        raise CliFailure(
                            "shadow.stage_timeout", "PR source verification timed out"
                        )
                    digest.update(chunk)
            if digest.hexdigest() != entry["object"]:
                raise CliFailure(
                    "shadow.stage_invalid", "PR source bytes differ from Git"
                )
            observed_files.add(path)
    if observed_dirs != expected_dirs or observed_files != set(expected_files):
        raise CliFailure("shadow.stage_invalid", "PR source inventory changed")


def _verify_pr_source_files(source: Path, entries: list[dict[str, object]]) -> None:
    try:
        _verify_pr_source_files_unchecked(source, entries)
    except OSError as exc:
        raise CliFailure(
            "shadow.stage_invalid", "PR source cannot be read safely"
        ) from exc


def plan_shadow_pr_source(args: argparse.Namespace) -> dict[str, object]:
    """Plan a bounded, exact-object source projection without executing it."""
    state = status_shadow_pr(args)
    shadow = Path(str(args.shadow)).expanduser().resolve(strict=True)
    lane = Path(str(state["lane"]))
    captured = json.loads(_bounded_file(lane / "lane.json", 64 * 1024))["plan"]
    if (
        not state["shadow_snapshot_current"]
        or state["shadow_upstream_current"] is not True
    ):
        raise CliFailure(
            "shadow.plan_stale", "Shadow snapshot or upstream branch is not current"
        )
    live = plan_shadow_pr(
        argparse.Namespace(
            shadow=str(shadow), upstream=None, number=captured["pull_request"]["number"]
        )
    )
    original_pr = dict(captured["pull_request"])
    current_pr = dict(live["pull_request"])
    original_pr.pop("head_object_available", None)
    current_pr.pop("head_object_available", None)
    if (
        original_pr != current_pr
        or captured["shadow_commit"] != live["shadow_commit"]
        or captured["source_bundle_identity"] != live["source_bundle_identity"]
    ):
        raise CliFailure(
            "shadow.plan_stale", "Live PR differs from the captured source lane"
        )
    destination = Path(args.destination).expanduser()
    if destination.is_symlink() or destination.exists():
        raise CliFailure(
            "shadow.destination_exists", "Source stage destination already exists"
        )
    destination = destination.resolve(strict=False)
    upstream = Path(str(captured["upstream"]))
    if (
        destination == shadow
        or destination.is_relative_to(shadow)
        or shadow.is_relative_to(destination)
        or destination == upstream
        or destination.is_relative_to(upstream)
        or upstream.is_relative_to(destination)
        or not destination.parent.is_dir()
        or destination.parent.is_symlink()
    ):
        raise CliFailure(
            "shadow.destination_unsafe", "Source stage needs a separate real parent"
        )
    repository = lane / "remote.git"
    head = str(state["pull_request"]["head_commit"])
    entries, inventory = _pr_source_entries(repository, head)
    tree = _git(repository, "rev-parse", f"{head}^{{tree}}")
    if status_shadow_pr(args) != state:
        raise CliFailure("shadow.plan_stale", "PR lane changed during source planning")
    return _plan_identity(
        {
            "schema": "literate-ai/shadow-pr-source-plan@1",
            "pr_plan_identity": args.plan_identity,
            "shadow_commit": captured["shadow_commit"],
            "source_bundle_identity": captured["source_bundle_identity"],
            "head_commit": head,
            "tree_object": tree,
            "inventory_identity": inventory,
            "file_count": len(entries),
            "total_bytes": sum(int(entry["bytes"]) for entry in entries),
            "destination": str(destination),
            "effect": "read-only; no PR source was materialized or executed",
        }
    )


def stage_shadow_pr_source(args: argparse.Namespace) -> dict[str, object]:
    """Materialize exact regular blobs after an acknowledged, current plan."""
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required", "Source staging requires --acknowledge"
        )
    plan = plan_shadow_pr_source(args)
    if args.expect_plan != plan["plan_identity"]:
        raise CliFailure("shadow.plan_stale", "PR source plan changed before staging")
    destination = Path(str(plan["destination"]))
    parent = destination.parent
    lane = Path(str(status_shadow_pr(args)["lane"]))
    repository = lane / "remote.git"
    entries, identity = _pr_source_entries(repository, str(plan["head_commit"]))
    if identity != plan["inventory_identity"]:
        raise CliFailure("shadow.plan_stale", "PR source inventory changed")
    with tempfile.TemporaryDirectory(prefix=".shadow-source-", dir=parent) as temporary:
        staged = Path(temporary)
        source = staged / "source"
        source.mkdir(mode=0o700)
        deadline = time.monotonic() + _MAX_STAGE_SECONDS
        for entry in entries:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CliFailure("shadow.stage_timeout", "PR source staging timed out")
            target = source / str(entry["path"])
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            content = _pr_source_blob(
                repository,
                str(entry["object"]),
                int(entry["bytes"]),
                timeout=max(1, min(30, int(remaining))),
            )
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(target, flags, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                if os.name != "nt":
                    os.fchmod(
                        stream.fileno(),
                        0o700 if entry["mode"] == "100755" else 0o600,
                    )
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        (staged / "stage.json").write_bytes(
            _json_bytes(
                {
                    "schema": "literate-ai/shadow-pr-source-stage@1",
                    "plan": plan,
                    "entries": entries,
                    "qualification": "unqualified",
                    "effect": (
                        "exact source custody only; no isolated execution or acceptance"
                    ),
                }
            )
        )
        _verify_pr_source_files(source, entries)
        if plan_shadow_pr_source(args)["plan_identity"] != args.expect_plan:
            raise CliFailure("shadow.plan_stale", "PR or source changed during staging")
        try:
            publish_directory_exclusive(
                staged,
                destination,
                expected_source=directory_node(staged),
                expected_parent=directory_node(parent),
            )
        except (OSError, ValueError) as exc:
            raise CliFailure(
                "shadow.stage_publish_failed",
                "Source stage could not be published exclusively",
            ) from exc
    if status_shadow_pr_source(args)["plan_identity"] != args.expect_plan:
        raise CliFailure("shadow.stage_invalid", "Published PR source plan changed")
    return {
        "schema": "literate-ai/shadow-pr-source-stage-result@1",
        "plan_identity": args.expect_plan,
        "destination": str(destination),
        "head_commit": plan["head_commit"],
        "inventory_identity": plan["inventory_identity"],
        "file_count": plan["file_count"],
        "total_bytes": plan["total_bytes"],
        "qualification": "unqualified",
    }


def status_shadow_pr_source(args: argparse.Namespace) -> dict[str, object]:
    """Reopen exact staged source custody without trusting saved metadata alone."""
    lane_state = status_shadow_pr(args)
    destination = Path(args.destination).expanduser()
    if destination.is_symlink() or not destination.is_dir():
        raise CliFailure("shadow.stage_invalid", "PR source stage is missing or unsafe")
    destination = destination.resolve(strict=True)
    try:
        metadata = json.loads(
            _bounded_file(destination / "stage.json", 8 * 1024 * 1024)
        )
    except (CliFailure, UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.stage_invalid", "PR source stage metadata is invalid"
        ) from exc
    plan = metadata.get("plan") if isinstance(metadata, dict) else None
    entries = metadata.get("entries") if isinstance(metadata, dict) else None
    if (
        not isinstance(plan, dict)
        or not isinstance(entries, list)
        or set(metadata) != {"schema", "plan", "entries", "qualification", "effect"}
        or metadata.get("schema") != "literate-ai/shadow-pr-source-stage@1"
        or metadata.get("qualification") != "unqualified"
        or plan.get("schema") != "literate-ai/shadow-pr-source-plan@1"
        or plan.get("destination") != str(destination)
        or plan.get("pr_plan_identity") != args.plan_identity
    ):
        raise CliFailure("shadow.stage_invalid", "PR source stage metadata disagrees")
    unsigned = {key: value for key, value in plan.items() if key != "plan_identity"}
    if _plan_identity(unsigned)["plan_identity"] != plan.get("plan_identity"):
        raise CliFailure("shadow.stage_invalid", "PR source plan identity changed")
    repository = Path(str(lane_state["lane"])) / "remote.git"
    captured = json.loads(
        _bounded_file(Path(str(lane_state["lane"])) / "lane.json", 64 * 1024)
    )["plan"]
    actual_entries, identity = _pr_source_entries(
        repository, str(lane_state["pull_request"]["head_commit"])
    )
    if (
        entries != actual_entries
        or identity != plan.get("inventory_identity")
        or plan.get("shadow_commit") != captured["shadow_commit"]
        or plan.get("source_bundle_identity") != captured["source_bundle_identity"]
        or plan.get("head_commit") != lane_state["pull_request"]["head_commit"]
        or plan.get("tree_object")
        != _git(repository, "rev-parse", f"{plan['head_commit']}^{{tree}}")
        or plan.get("file_count") != len(entries)
        or plan.get("total_bytes") != sum(int(entry["bytes"]) for entry in entries)
        or {item.name for item in destination.iterdir()} != {"source", "stage.json"}
    ):
        raise CliFailure(
            "shadow.stage_invalid", "PR source stage differs from captured Git"
        )
    _verify_pr_source_files(destination / "source", actual_entries)
    return {
        "schema": "literate-ai/shadow-pr-source-status@1",
        "plan_identity": plan["plan_identity"],
        "destination": str(destination),
        "head_commit": plan["head_commit"],
        "inventory_identity": identity,
        "shadow_snapshot_current": lane_state["shadow_snapshot_current"],
        "shadow_upstream_current": lane_state["shadow_upstream_current"],
        "qualification": "unqualified",
        "effect": "read-only; current PR and isolated execution were not checked",
    }


def _json_bytes(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


def _bounded_bundle_digest(path: Path, code: str = "shadow.bundle_invalid") -> str:
    try:
        return native_file_digest(path, _MAX_BUNDLE_BYTES)[0]
    except (OSError, ValueError) as exc:
        raise CliFailure(code, "Bundle bytes or filesystem custody changed") from exc


def _create_bounded_bundle(upstream: Path, bundle: Path, refs: list[str]) -> None:
    def check_bundle_budget() -> None:
        if bundle.exists() and bundle.stat().st_size > _MAX_BUNDLE_BYTES:
            raise CliFailure(
                "shadow.bundle_unbounded", "Upstream bundle exceeds its size bound"
            )

    process = _bounded_git(
        upstream,
        "bundle",
        "create",
        str(bundle),
        *refs,
        timeout=90,
        stdout_limit=4096,
        stderr_limit=64 * 1024,
        failure_code="shadow.bundle_invalid",
        timeout_code="shadow.bundle_timeout",
        launch_code="shadow.git_unavailable",
        failure_message="Git could not create the source bundle within its bounds",
        interrupt_guard=check_bundle_budget,
    )
    if process.returncode or not bundle.is_file():
        raise CliFailure(
            "shadow.bundle_invalid", "Git could not create the source bundle"
        )
    check_bundle_budget()


def _directory_bytes(root: Path) -> int:
    total = 0
    for directory, _, files in os.walk(root):
        for name in files:
            try:
                total += (Path(directory) / name).stat().st_size
            except FileNotFoundError:
                # Git may remove a temporary pack or lock file after os.walk
                # lists it. A completed fetch is checked again below.
                continue
            except OSError as exc:
                raise CliFailure(
                    "shadow.fetch_unavailable",
                    "Remote fetch size could not be inspected",
                ) from exc
            if total > _MAX_FETCH_BYTES:
                return total
    return total


def _fetch_selected_refs(
    upstream: Path,
    destination: Path,
    selected: list[dict[str, object]],
    expected_forge: dict[str, str],
) -> Path:
    refs = [str(item["ref"]) for item in selected]
    commits = {str(item["ref"]): str(item["commit"]) for item in selected}
    if len({len(commit) for commit in commits.values()}) != 1:
        raise CliFailure("shadow.remote_invalid", "Remote object formats disagree")
    object_format = "sha256" if len(next(iter(commits.values()))) == 64 else "sha1"
    repository = destination / "remote.git"
    hooks = destination / "empty-hooks"
    hooks.mkdir()
    _git(
        destination,
        "-c",
        "init.templateDir=",
        "init",
        "--bare",
        "-q",
        f"--object-format={object_format}",
        str(repository),
    )
    remote_url = _git(upstream, "config", "--local", "--get", "remote.origin.url")
    if _forge_identity(remote_url) != expected_forge:
        raise CliFailure("shadow.forge_changed", "Upstream forge identity changed")

    def check_fetch_budget() -> None:
        if _directory_bytes(repository) > _MAX_FETCH_BYTES:
            raise CliFailure(
                "shadow.fetch_unbounded", "Remote fetch exceeded its byte bound"
            )

    process = _bounded_git(
        repository,
        "-c",
        f"core.hooksPath={hooks}",
        "fetch",
        "--no-tags",
        "--recurse-submodules=no",
        "--",
        remote_url,
        *(f"+{ref}:{ref}" for ref in refs),
        timeout=_MAX_FETCH_SECONDS,
        stdout_limit=4096,
        stderr_limit=64 * 1024,
        failure_code="shadow.fetch_failed",
        timeout_code="shadow.fetch_timeout",
        launch_code="shadow.fetch_unavailable",
        failure_message="Remote fetch did not complete within its bounds",
        interrupt_guard=check_fetch_budget,
        environment={"GIT_TERMINAL_PROMPT": "0"},
        allow_transport=True,
    )
    if process.returncode:
        raise CliFailure("shadow.fetch_failed", "Remote fetch did not complete")
    check_fetch_budget()
    for ref, expected_commit in commits.items():
        actual = _git(repository, "rev-parse", "--verify", f"{ref}^{{commit}}")
        if actual != expected_commit:
            raise CliFailure("shadow.plan_stale", "Remote ref changed during fetch")
    return repository


def create_shadow(args: argparse.Namespace) -> dict[str, object]:
    """Custody exact initial refs in a separate Git repository after plan review."""
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required", "Creation requires --acknowledge"
        )
    plan = plan_shadow(args, allow_existing=True)
    if args.expect_plan != plan["plan_identity"]:
        raise CliFailure(
            "shadow.plan_stale", "Current upstream state differs from the reviewed plan"
        )
    upstream = Path(str(plan["upstream"]))
    destination = Path(str(plan["shadow"]))
    parent = destination.parent
    if not parent.is_dir() or parent.is_symlink():
        raise CliFailure(
            "shadow.parent_invalid",
            "The shadow parent must be an existing real directory",
        )
    if destination.exists() or destination.is_symlink():
        try:
            existing = status_shadow(argparse.Namespace(shadow=str(destination)))
            owned = destination / ".literate-shadow"
            registry = json.loads(_bounded_file(owned / "registry.json", 64 * 1024))
            journal = _bounded_file(owned / "journal.jsonl", 1024 * 1024)
            if (
                registry.get("create_plan_identity") == args.expect_plan
                and registry.get("branches") == plan["branches"]
                and len(journal.splitlines()) == 1
            ):
                return {
                    "schema": "literate-ai/shadow-create-result@1",
                    "shadow": str(destination),
                    "shadow_commit": existing["shadow_commit"],
                    "source_bundle_identity": existing["source_bundle_identity"],
                    "branches": plan["branches"],
                    "qualification": "unqualified",
                }
        except (CliFailure, ValueError, TypeError, json.JSONDecodeError):
            pass
        raise CliFailure(
            "shadow.destination_exists", "The shadow destination already exists"
        )
    with tempfile.TemporaryDirectory(prefix=".shadow-stage-", dir=parent) as temporary:
        bundle = Path(temporary) / "source.bundle"
        selected = plan["branches"]
        refs = [str(item["ref"]) for item in selected]
        _create_bounded_bundle(upstream, bundle, refs)
        observed = {}
        for line in _git(upstream, "bundle", "list-heads", str(bundle)).splitlines():
            commit, separator, ref = line.partition(" ")
            if not separator or not _HEX_COMMIT.fullmatch(commit):
                raise CliFailure(
                    "shadow.bundle_invalid", "Bundle head identity is invalid"
                )
            observed[ref] = commit
        if observed != {str(item["ref"]): str(item["commit"]) for item in selected}:
            raise CliFailure(
                "shadow.plan_stale", "Upstream refs changed while creating the bundle"
            )
        _git(upstream, "bundle", "verify", str(bundle), timeout=90)
        if plan_shadow(args, allow_existing=True)["plan_identity"] != args.expect_plan:
            raise CliFailure(
                "shadow.plan_stale", "Upstream refs changed after bundle creation"
            )
        digest = _bounded_bundle_digest(bundle)
        object_name = f"sha256-{digest}.bundle"
        staged_shadow = Path(temporary) / "repository"
        staged_shadow.mkdir(mode=0o700)
        owned = staged_shadow / ".literate-shadow"
        owned.mkdir(mode=0o700)
        objects = owned / "objects"
        objects.mkdir(mode=0o700)
        hooks = owned / "empty-hooks"
        hooks.mkdir()
        shutil.copyfile(bundle, objects / object_name)
        if _bounded_bundle_digest(objects / object_name) != digest:
            raise CliFailure("shadow.bundle_invalid", "Copied source bundle changed")
        registry = {
            "schema": "literate-ai/shadow-registry@1",
            "upstream": plan["upstream"],
            "forge": plan["forge"],
            "branches": selected,
            "source_bundle": object_name,
            "source_bundle_identity": f"sha256:{digest}",
            "projection_version": 1,
            "source_layout_mapping": None,
            "target_capabilities": [],
            "qualification": "unqualified",
            "create_plan_identity": args.expect_plan,
        }
        (owned / "registry.json").write_bytes(_json_bytes(registry))
        journal = {
            "schema": "literate-ai/shadow-journal-event@1",
            "operation": "create",
            "plan_identity": args.expect_plan,
            "source_bundle_identity": f"sha256:{digest}",
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        (owned / "journal.jsonl").write_bytes(_json_bytes(journal))
        _git(staged_shadow, "-c", "init.templateDir=", "init", "-q", "-b", "main")
        # Custody records are raw bytes. Porcelain add/status would consult
        # repository attributes and could run configured content filters.
        relatives = [
            ".literate-shadow/registry.json",
            ".literate-shadow/journal.jsonl",
            f".literate-shadow/objects/{object_name}",
        ]
        for relative in relatives:
            oid = _shadow_git(
                staged_shadow,
                "hash-object",
                "-w",
                "--no-filters",
                relative,
                timeout=90,
            )
            _shadow_git(
                staged_shadow,
                "update-index",
                "--add",
                "--cacheinfo",
                f"100644,{oid},{relative}",
            )
        tree = _shadow_git(staged_shadow, "write-tree")
        identity_environment = {
            "GIT_AUTHOR_NAME": "Literate AI Shadow",
            "GIT_AUTHOR_EMAIL": "shadow@literate-ai.invalid",
            "GIT_COMMITTER_NAME": "Literate AI Shadow",
            "GIT_COMMITTER_EMAIL": "shadow@literate-ai.invalid",
        }
        commit = _shadow_git(
            staged_shadow,
            "-c",
            "commit.gpgsign=false",
            "commit-tree",
            tree,
            "-m",
            "Create initial upstream shadow custody",
            environment=identity_environment,
        )
        _shadow_git(
            staged_shadow, "update-ref", "refs/heads/main", commit, "0" * len(commit)
        )
        if (
            {item.name for item in staged_shadow.iterdir()}
            != {
                ".git",
                ".literate-shadow",
            }
            or {item.name for item in owned.iterdir()}
            != {
                "objects",
                "empty-hooks",
                "registry.json",
                "journal.jsonl",
            }
            or {item.name for item in objects.iterdir()} != {object_name}
            or tuple(hooks.iterdir())
            or not _raw_worktree_matches(staged_shadow, commit, relatives)
        ):
            raise CliFailure("shadow.foreign_write", "Shadow changed during creation")
        try:
            publish_directory_between_owned_parents_exclusive(
                staged_shadow,
                destination,
                expected_source=directory_node(staged_shadow),
                expected_source_parent=directory_node(Path(temporary)),
                expected_destination_parent=directory_node(parent),
            )
        except FileExistsError as exc:
            raise CliFailure(
                "shadow.destination_exists",
                "The shadow destination appeared before creation",
            ) from exc
        except CliFailure:
            raise
        except (OSError, ValueError) as exc:
            raise CliFailure(
                "shadow.publish_failed", "The verified shadow could not be published"
            ) from exc
    return {
        "schema": "literate-ai/shadow-create-result@1",
        "shadow": str(destination),
        "shadow_commit": commit,
        "source_bundle_identity": registry["source_bundle_identity"],
        "branches": selected,
        "qualification": "unqualified",
    }


def _bounded_file(path: Path, maximum: int) -> bytes:
    """Bind a finite metadata read to its regular file and safe ancestors."""
    path = Path(os.path.abspath(path))
    descriptor = None

    def witness(value):
        return (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_nlink,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )

    def binding(value):
        # Compare full stamps only within the same API. Windows path/fd ctime
        # meanings differ; these fields bind the two observations interoperably.
        return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns

    try:
        require_safe_directory(path.parent)
        ancestors = tuple((parent, directory_node(parent)) for parent in path.parents)
        before = os.stat(path, follow_symlinks=False)
        if (
            stat_is_link_or_reparse(before)
            or not stat.S_ISREG(before.st_mode)
            or before.st_size > maximum
        ):
            raise ValueError("unsafe custody file")
        flags = os.O_RDONLY
        for name in ("O_BINARY", "O_CLOEXEC", "O_NOFOLLOW", "O_NONBLOCK"):
            flags |= getattr(os, name, 0)
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if (
            stat_is_link_or_reparse(opened)
            or not stat.S_ISREG(opened.st_mode)
            or binding(opened) != binding(before)
        ):
            raise ValueError("custody file replaced")
        content = bytearray()
        while len(content) <= maximum:
            chunk = os.read(descriptor, min(64 * 1024, maximum + 1 - len(content)))
            if not chunk:
                break
            content.extend(chunk)
        closed = os.fstat(descriptor)
        os.close(descriptor)
        descriptor = None
        after = os.stat(path, follow_symlinks=False)
        if (
            len(content) > maximum
            or len(content) != opened.st_size
            or witness(closed) != witness(opened)
            or witness(after) != witness(before)
        ):
            raise ValueError("custody file changed")
        # Reuse the native owner's deferred/coarse timestamp content recheck,
        # comparing its freshly verified bytes to the bounded payload above.
        digest, size = native_file_digest(path, maximum)
        if (digest, size) != (hashlib.sha256(content).hexdigest(), len(content)):
            raise ValueError("custody content changed")
        final = os.stat(path, follow_symlinks=False)
        require_safe_directory(path.parent)
        if witness(final) != witness(before) or ancestors != tuple(
            (parent, directory_node(parent)) for parent in path.parents
        ):
            raise ValueError("custody path changed")
        return bytes(content)
    except (OSError, ValueError, UnsafeFilesystemPathError) as exc:
        raise CliFailure(
            "shadow.custody_invalid",
            "Shadow custody file is missing, unsafe or changed",
        ) from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _remote_heads(upstream: Path, refs: list[str]) -> dict[str, str]:
    remote = _git(upstream, "config", "--local", "--get", "remote.origin.url")
    _forge_identity(remote)
    # Repository-local SSH/helper configuration is upstream-controlled. Only
    # the operator's authentication configuration belongs in this transport.
    # Temporary proof storage changes neither upstream nor shadow repository.
    with tempfile.TemporaryDirectory(prefix="litai-shadow-remote-") as temporary:
        neutral = Path(temporary).resolve()
        _git(neutral, "-c", "init.templateDir=", "init", "--bare", "-q", str(neutral))
        output = _git(
            neutral,
            "ls-remote",
            "--heads",
            "--",
            remote,
            *refs,
            timeout=15,
            max_output=_MAX_BRANCHES * (_MAX_REF_CHARS + 96),
            allow_transport=True,
        )
    observed = {}
    for line in output.splitlines():
        commit, separator, ref = line.partition("\t")
        if not separator or not _HEX_COMMIT.fullmatch(commit) or ref in observed:
            raise CliFailure("shadow.remote_invalid", "Remote ref response is invalid")
        observed[ref] = commit
    if any(ref not in refs for ref in observed):
        raise CliFailure("shadow.remote_invalid", "Remote returned an unselected ref")
    return observed


def _custody_tree(shadow: Path, commit: str) -> dict[str, str]:
    entries = _git(
        shadow,
        "ls-tree",
        "-r",
        "-z",
        "--full-tree",
        commit,
        max_output=128 * 1024,
    )
    expected = {}
    for entry in entries.split("\x00"):
        if not entry:
            continue
        metadata, separator, relative = entry.partition("\t")
        fields = metadata.split(" ")
        if (
            not separator
            or len(fields) != 3
            or fields[:2] != ["100644", "blob"]
            or not _HEX_COMMIT.fullmatch(fields[2])
            or relative in expected
        ):
            raise ValueError("invalid custody tree")
        expected[relative] = fields[2]
    return expected


def _custody_index(shadow: Path, index_path: Path | None = None) -> dict[str, str]:
    before = (
        None if index_path is None else native_file_digest(index_path, 8 * 1024 * 1024)
    )
    staged = _git(
        shadow,
        "ls-files",
        "--stage",
        "-z",
        max_output=128 * 1024,
        environment=None if index_path is None else {"GIT_INDEX_FILE": str(index_path)},
    )
    if (
        index_path is not None
        and native_file_digest(index_path, 8 * 1024 * 1024) != before
    ):
        raise ValueError("Git index changed while observed")
    index = {}
    for entry in staged.split("\x00"):
        if not entry:
            continue
        metadata, separator, relative = entry.partition("\t")
        fields = metadata.split(" ")
        if (
            not separator
            or len(fields) != 3
            or fields[0] != "100644"
            or fields[2] != "0"
            or not _HEX_COMMIT.fullmatch(fields[1])
            or relative in index
        ):
            raise ValueError("invalid custody index")
        index[relative] = fields[1]
    return index


def _raw_file_oid(shadow: Path, path: Path) -> str:
    before = native_file_digest(path, _MAX_BUNDLE_BYTES)
    if os.name != "nt" and path.lstat().st_mode & 0o111:
        raise ValueError("executable custody file")
    observed = _git(shadow, "hash-object", "--no-filters", "--", str(path), timeout=90)
    if native_file_digest(path, _MAX_BUNDLE_BYTES) != before:
        raise ValueError("custody file changed")
    return observed


def _raw_worktree_matches(shadow: Path, commit: str, relatives: list[str]) -> bool:
    """Compare exact raw custody blobs and the index without worktree conversion."""
    try:
        require_safe_directory(shadow / ".git")
        expected = _custody_tree(shadow, commit)
        return (
            set(expected) == set(relatives)
            and all(
                _raw_file_oid(shadow, shadow / path) == oid
                for path, oid in expected.items()
            )
            and _custody_index(shadow) == expected
        )
    except (CliFailure, OSError, ValueError):
        return False


def _shadow_git(root: Path, *arguments: str, **options) -> str:
    """Guard independent administration around each internal Git mutation."""
    _require_shadow_git_directory(root)
    result = _git(root, *arguments, **options)
    _require_shadow_git_directory(root)
    return result


def _require_shadow_git_directory(shadow: Path) -> None:
    git = shadow / ".git"
    try:
        require_safe_directory(git)
        if os.path.lexists(git / "commondir"):
            raise UnsafeFilesystemPathError("Shadow Git administration is shared")
        for relative in (
            "refs",
            "refs/heads",
            "logs",
            "logs/refs",
            "logs/refs/heads",
        ):
            path = git / relative
            if os.path.lexists(path):
                require_safe_directory(path)

        def regular_file(node):
            if (
                stat_is_link_or_reparse(node)
                or not stat.S_ISREG(node.st_mode)
                or node.st_nlink != 1
            ):
                raise UnsafeFilesystemPathError(
                    "Shadow Git file is redirected or shared"
                )

        for relative in (
            "HEAD",
            "config",
            "config.worktree",
            "index",
            "index.lock",
            "packed-refs",
            "packed-refs.lock",
            "ORIG_HEAD",
            "refs/heads/main",
            "refs/heads/main.lock",
            "logs/HEAD",
            "logs/refs/heads/main",
        ):
            path = git / relative
            if os.path.lexists(path):
                regular_file(path.lstat())
        # Even immutable objects may be freshened by Git. Refuse redirected or
        # hard-linked object leaves as well as directory aliases before writes.
        # The shadow ledger stores upstream history as opaque bounded bundles;
        # these are its own small object database and optional reftable metadata.
        count = 0
        for name in ("objects", "reftable"):
            base = git / name
            if not os.path.lexists(base):
                continue
            pending = [(base, 0)]
            while pending:
                directory, depth = pending.pop()
                require_safe_directory(directory)
                with os.scandir(directory) as entries:
                    for entry in entries:
                        count += 1
                        if count > 8192:
                            raise UnsafeFilesystemPathError(
                                "Shadow Git metadata exceeds its entry bound"
                            )
                        path = Path(entry.path)
                        # Windows directory-entry hints do not carry full link
                        # metadata. Use a no-follow full stat before admission.
                        node = os.stat(path, follow_symlinks=False)
                        if stat_is_link_or_reparse(node):
                            raise UnsafeFilesystemPathError(
                                "Shadow Git metadata contains an alias"
                            )
                        if stat.S_ISDIR(node.st_mode):
                            if depth >= 8:
                                raise UnsafeFilesystemPathError(
                                    "Shadow Git metadata exceeds its depth bound"
                                )
                            pending.append((path, depth + 1))
                        else:
                            regular_file(node)
                            if (
                                name == "objects"
                                and path.relative_to(base).as_posix().casefold()
                                in {
                                    "info/alternates",
                                    "info/http-alternates",
                                }
                                and node.st_size
                            ):
                                raise UnsafeFilesystemPathError(
                                    "Shadow Git objects use foreign storage"
                                )
    except (OSError, UnsafeFilesystemPathError) as exc:
        raise CliFailure(
            "shadow.root_invalid", "Shadow Git administration is unsafe"
        ) from exc


def status_shadow(args: argparse.Namespace) -> dict[str, object]:
    candidate = Path(args.shadow).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise CliFailure("shadow.root_invalid", "Shadow root must be a real directory")
    shadow = candidate.resolve(strict=True)
    _require_shadow_git_directory(shadow)
    if (
        Path(_git(shadow, "rev-parse", "--show-toplevel")).resolve(strict=True)
        != shadow
    ):
        raise CliFailure("shadow.root_invalid", "Select the shadow repository root")
    if _git(shadow, "symbolic-ref", "--short", "HEAD") != "main":
        raise CliFailure("shadow.root_invalid", "Shadow must be on its main branch")
    owned = shadow / ".literate-shadow"
    if owned.is_symlink() or not owned.is_dir():
        raise CliFailure(
            "shadow.custody_invalid", "Shadow custody directory is missing"
        )
    registry_bytes = _bounded_file(owned / "registry.json", 64 * 1024)
    journal_bytes = _bounded_file(owned / "journal.jsonl", 1024 * 1024)
    try:
        registry = json.loads(registry_bytes)
        events = [json.loads(line) for line in journal_bytes.splitlines()]
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.custody_invalid", "Shadow custody JSON is invalid"
        ) from exc
    if (
        not isinstance(registry, dict)
        or registry.get("schema") != "literate-ai/shadow-registry@1"
        or registry.get("qualification") != "unqualified"
        or not isinstance(events, list)
        or not 1 <= len(events) <= _MAX_JOURNAL_EVENTS
        or not isinstance(events[0], dict)
        or events[0].get("schema") != "literate-ai/shadow-journal-event@1"
        or events[0].get("operation") != "create"
        or events[0].get("plan_identity") != registry.get("create_plan_identity")
    ):
        raise CliFailure(
            "shadow.custody_invalid", "Shadow registry and journal disagree"
        )
    bundle_identities = []
    previous_identity = None
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            raise CliFailure(
                "shadow.custody_invalid", "Shadow journal event is not an object"
            )
        identity = event.get("source_bundle_identity")
        if (
            event.get("schema") != "literate-ai/shadow-journal-event@1"
            or not isinstance(identity, str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", identity)
            or (index == 0 and event.get("operation") != "create")
            or (
                index > 0
                and (
                    event.get("operation") != "sync"
                    or event.get("previous_bundle_identity") != previous_identity
                    or not isinstance(event.get("plan_identity"), str)
                )
            )
        ):
            raise CliFailure(
                "shadow.custody_invalid", "Shadow journal chain is invalid"
            )
        bundle_identities.append(identity)
        previous_identity = identity
    if bundle_identities[-1] != registry.get("source_bundle_identity") or (
        len(events) > 1 and events[-1].get("branches") != registry.get("branches")
    ):
        raise CliFailure("shadow.custody_invalid", "Shadow journal tip disagrees")
    digest = registry.get("source_bundle_identity")
    name = registry.get("source_bundle")
    if (
        not isinstance(digest, str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
        or name != f"sha256-{digest[7:]}.bundle"
    ):
        raise CliFailure("shadow.custody_invalid", "Shadow bundle identity is invalid")
    objects = owned / "objects"
    hooks = owned / "empty-hooks"
    bundle = objects / name
    if (
        objects.is_symlink()
        or hooks.is_symlink()
        or not objects.is_dir()
        or not hooks.is_dir()
        or bundle.is_symlink()
        or not bundle.is_file()
        or bundle.stat().st_size > _MAX_BUNDLE_BYTES
    ):
        raise CliFailure("shadow.custody_invalid", "Shadow bundle is missing or unsafe")
    expected_names = {f"sha256-{identity[7:]}.bundle" for identity in bundle_identities}
    if {item.name for item in objects.iterdir()} != expected_names:
        raise CliFailure("shadow.custody_invalid", "Shadow bundle inventory changed")
    for identity in bundle_identities:
        candidate_bundle = objects / f"sha256-{identity[7:]}.bundle"
        if (
            candidate_bundle.is_symlink()
            or not candidate_bundle.is_file()
            or candidate_bundle.stat().st_size > _MAX_BUNDLE_BYTES
        ):
            raise CliFailure(
                "shadow.custody_invalid", "Shadow bundle is missing or unsafe"
            )
        if (
            _bounded_bundle_digest(candidate_bundle, "shadow.custody_invalid")
            != identity[7:]
        ):
            raise CliFailure("shadow.custody_invalid", "Shadow bundle digest changed")
    _git(shadow, "bundle", "verify", str(bundle), timeout=90)
    selected = registry.get("branches")
    if not isinstance(selected, list) or not 1 <= len(selected) <= _MAX_BRANCHES:
        raise CliFailure("shadow.custody_invalid", "Shadow branch registry is invalid")
    expected = {}
    for item in selected:
        if not isinstance(item, dict) or set(item) != {"ref", "commit"}:
            raise CliFailure("shadow.custody_invalid", "Shadow branch entry is invalid")
        ref, commit = item["ref"], item["commit"]
        if (
            not isinstance(ref, str)
            or not ref.startswith("refs/heads/")
            or len(ref) > len("refs/heads/") + _MAX_REF_CHARS
            or not isinstance(commit, str)
            or not _HEX_COMMIT.fullmatch(commit)
            or ref in expected
        ):
            raise CliFailure("shadow.custody_invalid", "Shadow branch entry is invalid")
        expected[ref] = commit
    actual = {}
    for line in _git(shadow, "bundle", "list-heads", str(bundle)).splitlines():
        commit, separator, ref = line.partition(" ")
        if not separator or ref in actual:
            raise CliFailure(
                "shadow.custody_invalid", "Shadow bundle heads are invalid"
            )
        actual[ref] = commit
    if actual != expected:
        raise CliFailure("shadow.custody_invalid", "Shadow bundle heads changed")
    if (
        {item.name for item in shadow.iterdir()} != {".git", ".literate-shadow"}
        or {item.name for item in owned.iterdir()}
        != {"objects", "empty-hooks", "registry.json", "journal.jsonl"}
        or {item.name for item in objects.iterdir()} != expected_names
        or tuple(hooks.iterdir())
    ):
        raise CliFailure("shadow.custody_invalid", "Shadow custody layout changed")
    relatives = [
        ".literate-shadow/registry.json",
        ".literate-shadow/journal.jsonl",
        *(f".literate-shadow/objects/{item}" for item in expected_names),
    ]
    if not _raw_worktree_matches(shadow, "HEAD", relatives):
        raise CliFailure(
            "shadow.custody_invalid", "Shadow repository has local changes"
        )
    upstream_value = registry.get("upstream")
    if not isinstance(upstream_value, str) or not Path(upstream_value).is_absolute():
        raise CliFailure("shadow.custody_invalid", "Shadow upstream locator is invalid")
    upstream = Path(upstream_value)
    reasons = []
    local_current = False
    remote_current: bool | None = None
    if upstream.is_symlink() or not upstream.is_dir():
        reasons.append("upstream-unavailable")
    else:
        try:
            if (
                Path(_git(upstream, "rev-parse", "--show-toplevel")).resolve(
                    strict=True
                )
                != upstream
            ):
                reasons.append("upstream-root-changed")
            if _forge_identity(
                _git(upstream, "config", "--local", "--get", "remote.origin.url")
            ) != registry.get("forge"):
                reasons.append("forge-identity-changed")
            for ref, commit in expected.items():
                if _branch_commit(upstream, ref.removeprefix("refs/heads/")) != commit:
                    reasons.append(f"upstream-ref-changed:{ref}")
            local_current = not reasons
            try:
                remote = _remote_heads(upstream, list(expected))
            except CliFailure:
                reasons.append("remote-inspection-unavailable")
            else:
                remote_current = remote == expected
                for ref, commit in expected.items():
                    if ref not in remote:
                        reasons.append(f"remote-ref-missing:{ref}")
                    elif remote[ref] != commit:
                        reasons.append(f"remote-ref-changed:{ref}")
        except CliFailure:
            reasons.append("upstream-inspection-failed")
    from .shadow_lifecycle import read_lifecycle_summary

    return {
        "schema": "literate-ai/shadow-status@1",
        "shadow": str(shadow),
        "shadow_commit": _git(shadow, "rev-parse", "HEAD"),
        "source_bundle_identity": digest,
        "branches": selected,
        "local_refs_current": local_current,
        "remote_refs_current": remote_current,
        "upstream_current": not reasons,
        "currentness_reasons": reasons,
        "qualification": "unqualified",
        "lifecycle": read_lifecycle_summary(shadow),
    }


def _require_ancestor(upstream: Path, previous: str, current: str) -> None:
    result = _bounded_git(
        upstream,
        "merge-base",
        "--is-ancestor",
        previous,
        current,
        timeout=10,
        stdout_limit=4096,
        failure_code="shadow.ancestry_unavailable",
        failure_message="Git ancestry inspection did not complete",
    )
    if result.returncode == 1:
        raise CliFailure(
            "shadow.non_fast_forward", "Selected upstream branch was rewritten"
        )
    if result.returncode:
        raise CliFailure(
            "shadow.ancestry_invalid", "Selected upstream ancestry is unavailable"
        )


def plan_shadow_sync(args: argparse.Namespace) -> dict[str, object]:
    state = status_shadow(args)
    shadow = Path(str(state["shadow"]))
    registry = json.loads(
        _bounded_file(shadow / ".literate-shadow" / "registry.json", 64 * 1024)
    )
    upstream = _upstream_root(str(registry["upstream"]))
    forge = _forge_identity(
        _git(upstream, "config", "--local", "--get", "remote.origin.url")
    )
    if forge != registry["forge"]:
        raise CliFailure("shadow.forge_changed", "Upstream forge identity changed")
    prior = {str(item["ref"]): str(item["commit"]) for item in state["branches"]}
    additions = args.add_branch or []
    if len(prior) + len(additions) > _MAX_BRANCHES:
        raise CliFailure("shadow.branches_unbounded", "Too many selected branches")
    if len(set(additions)) != len(additions) or any(
        f"refs/heads/{branch}" in prior for branch in additions
    ):
        raise CliFailure("shadow.branch_duplicate", "A selected branch is repeated")
    all_refs = [*prior, *(f"refs/heads/{branch}" for branch in additions)]
    for branch in additions:
        if not branch or len(branch) > _MAX_REF_CHARS or branch.startswith("-"):
            raise CliFailure(
                "shadow.branch_invalid", "The branch name is outside its finite bound"
            )
        _git(upstream, "check-ref-format", "--branch", branch)
    remote = _remote_heads(upstream, all_refs) if args.remote else None
    if remote is not None and set(remote) != set(all_refs):
        raise CliFailure("shadow.remote_missing", "A selected remote branch is missing")
    selected = []
    for ref, previous in prior.items():
        current = (
            remote[ref]
            if remote is not None
            else _branch_commit(upstream, ref.removeprefix("refs/heads/"))
        )
        if remote is None:
            _require_ancestor(upstream, previous, current)
        selected.append(
            {
                "ref": ref,
                "previous_commit": previous,
                "commit": current,
                "change": "unchanged" if previous == current else "advanced",
            }
        )
    for branch in additions:
        commit = (
            remote[f"refs/heads/{branch}"]
            if remote is not None
            else _branch_commit(upstream, branch)
        )
        selected.append(
            {
                "ref": f"refs/heads/{branch}",
                "previous_commit": None,
                "commit": commit,
                "change": "added",
            }
        )
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-sync-plan@1",
        "shadow": str(shadow),
        "shadow_commit": state["shadow_commit"],
        "source_bundle_identity": state["source_bundle_identity"],
        "upstream": str(upstream),
        "forge": forge,
        "source": "remote" if args.remote else "local",
        "branches": selected,
        "effect": "read-only; no refs were fetched or shadow state changed",
    }
    return _plan_identity(body)


def _worktree_matches_old(shadow: Path, old: str, names: list[str]) -> bool:
    owned = shadow / ".literate-shadow"
    try:
        if (
            {item.name for item in shadow.iterdir()} != {".git", ".literate-shadow"}
            or {item.name for item in owned.iterdir()}
            != {"objects", "empty-hooks", "registry.json", "journal.jsonl"}
            or {item.name for item in (owned / "objects").iterdir()} != set(names)
            or tuple((owned / "empty-hooks").iterdir())
        ):
            return False
        return _raw_worktree_matches(
            shadow,
            old,
            [
                ".literate-shadow/registry.json",
                ".literate-shadow/journal.jsonl",
                *(f".literate-shadow/objects/{name}" for name in names),
            ],
        )
    except (CliFailure, OSError):
        return False


def _worktree_matches_transition(
    shadow: Path, old: str, new: str, old_names: list[str], new_name: str
) -> bool:
    owned = shadow / ".literate-shadow"
    objects, hooks = owned / "objects", owned / "empty-hooks"
    try:
        for directory in (shadow / ".git", owned, objects, hooks):
            require_safe_directory(directory)
        if (
            {item.name for item in shadow.iterdir()} != {".git", ".literate-shadow"}
            or not {"objects", "empty-hooks"}
            <= {item.name for item in owned.iterdir()}
            <= {"objects", "empty-hooks", "registry.json", "journal.jsonl"}
            or {item.name for item in objects.iterdir()}
            not in (set(old_names), {*old_names, new_name})
            or tuple(hooks.iterdir())
        ):
            return False
        old_tree, new_tree = _custody_tree(shadow, old), _custody_tree(shadow, new)
        old_paths = {
            ".literate-shadow/registry.json",
            ".literate-shadow/journal.jsonl",
            *(f".literate-shadow/objects/{name}" for name in old_names),
        }
        new_relative = f".literate-shadow/objects/{new_name}"
        if set(old_tree) != old_paths or set(new_tree) != old_paths | {new_relative}:
            return False
        recovery = shadow / ".git" / ("literate-shadow.apply-" + new)
        index = shadow / ".git" / "index"
        observed_index = (
            index if os.path.lexists(index) else recovery / "previous.index"
        )
        if _custody_index(shadow, observed_index) not in (old_tree, new_tree):
            return False
        metadata = [".literate-shadow/registry.json", ".literate-shadow/journal.jsonl"]
        for relative in new_tree:
            path = shadow / relative
            if not os.path.lexists(path):
                if relative == new_relative:
                    continue
                if relative not in metadata:
                    return False
                backup = recovery / f"{metadata.index(relative)}.old"
                if _raw_file_oid(shadow, backup) != old_tree[relative]:
                    return False
            elif _raw_file_oid(shadow, path) not in {
                old_tree.get(relative),
                new_tree[relative],
            }:
                return False
        return True
    except (CliFailure, OSError, ValueError):
        return False


def _committed_bytes(shadow: Path, commit: str, relative: str) -> bytes:
    object_name = f"{commit}:{relative}"
    try:
        size = int(_git(shadow, "cat-file", "-s", object_name))
    except (CliFailure, ValueError) as exc:
        raise CliFailure(
            "shadow.pending_invalid", "Pending metadata object is missing"
        ) from exc
    if size > 1024 * 1024:
        raise CliFailure(
            "shadow.pending_invalid", "Pending metadata object is unbounded"
        )
    try:
        result = _bounded_git(
            shadow,
            "show",
            object_name,
            timeout=10,
            stdout_limit=size,
            failure_code="shadow.pending_invalid",
            failure_message="Pending metadata could not be read within its bounds",
        )
        if result.returncode or len(result.stdout) != size:
            raise ValueError("pending metadata read failed")
        return result.stdout
    except (OSError, ValueError) as exc:
        raise CliFailure(
            "shadow.pending_invalid", "Pending metadata is invalid"
        ) from exc


def _materialize_raw_sync(
    shadow: Path, old: str, new: str, old_names: list[str], bundle_name: str
) -> None:
    """Publish three raw blobs with retained backups and resumable no-replace moves.

    This is cooperative custody, not hostile-process containment. Never delete
    uncertain preparations or backups, including when a closing guard refuses.
    """
    git = shadow / ".git"
    require_safe_directory(git)
    git_node = directory_node(git)
    stage = git / ("literate-shadow.apply-" + new)
    old_tree, new_tree = _custody_tree(shadow, old), _custody_tree(shadow, new)
    # The outer OS lock serializes framework resumes. The standard index.lock
    # excludes ordinary Git writers and retains this operation's claim on crash.
    index_lock = git / "index.lock"
    reservation = _json_bytes(
        {"schema": "literate-ai/shadow-index-reservation@1", "old": old, "new": new}
    )
    if not os.path.lexists(index_lock):
        with index_lock.open("xb") as stream:
            stream.write(reservation)
            stream.flush()
            os.fsync(stream.fileno())
    if _bounded_file(index_lock, 16 * 1024) != reservation:
        raise ValueError("foreign Git index reservation")
    relatives = [
        ".literate-shadow/registry.json",
        ".literate-shadow/journal.jsonl",
        f".literate-shadow/objects/{bundle_name}",
    ]
    files = []
    for relative in relatives:
        oid = new_tree[relative]
        size = int(_git(shadow, "cat-file", "-s", oid))
        maximum = _MAX_BUNDLE_BYTES if relative == relatives[2] else 1024 * 1024
        if not 0 <= size <= maximum:
            raise ValueError("unbounded pending blob")
        files.append(
            {"path": relative, "old": old_tree.get(relative), "new": oid, "bytes": size}
        )
    manifest = _json_bytes(
        {
            "schema": "literate-ai/shadow-raw-sync@1",
            "old": old,
            "new": new,
            "files": files,
        }
    )
    if not os.path.lexists(stage):
        preparation = Path(tempfile.mkdtemp(prefix="ls-", dir=git))
        # Git writes only this private index, never the checked live index.
        _shadow_git(
            shadow,
            "read-tree",
            new,
            environment={"GIT_INDEX_FILE": str(preparation / "next.index")},
        )
        for index, item in enumerate(files):
            payload = preparation / f"{index}.new"
            with payload.open("xb") as stream:
                result = _bounded_git(
                    shadow,
                    "cat-file",
                    "blob",
                    item["new"],
                    timeout=90,
                    stdout_limit=item["bytes"],
                    stdout_sink=stream,
                    failure_code="shadow.pending_invalid",
                    failure_message="Pending raw blob could not be materialized",
                )
                stream.flush()
                os.fsync(stream.fileno())
            if (
                result.returncode
                or payload.stat().st_size != item["bytes"]
                or _raw_file_oid(shadow, payload) != item["new"]
            ):
                raise ValueError("invalid prepared raw blob")
        with (preparation / "manifest.json").open("xb") as stream:
            stream.write(manifest)
            stream.flush()
            os.fsync(stream.fileno())
        publish_directory_exclusive(
            preparation,
            stage,
            expected_source=directory_node(preparation),
            expected_parent=git_node,
        )
    parents = {
        path: directory_node(path)
        for path in (
            git,
            stage,
            shadow / ".literate-shadow",
            shadow / ".literate-shadow" / "objects",
        )
    }

    def guard():
        if (
            _git(shadow, "symbolic-ref", "--short", "HEAD") != "main"
            or _git(shadow, "rev-parse", "HEAD") != new
        ):
            raise ValueError("raw sync branch changed")
        if any(directory_node(path) != node for path, node in parents.items()):
            raise ValueError("raw sync parent changed")
        if _bounded_file(stage / "manifest.json", 16 * 1024) != manifest:
            raise ValueError("raw sync manifest changed")
        allowed = {
            "manifest.json",
            *(f"{i}.new" for i in range(3)),
            "0.old",
            "1.old",
            "next.index",
            "previous.index",
            "index.reservation.json",
        }
        for count, entry in enumerate(stage.iterdir()):
            if count >= len(allowed) or entry.name not in allowed:
                raise ValueError("foreign raw sync stage entry")
        for index, item in enumerate(files):
            for suffix, oid in (("new", item["new"]), ("old", item["old"])):
                payload = stage / f"{index}.{suffix}"
                if os.path.lexists(payload) and (
                    oid is None or _raw_file_oid(shadow, payload) != oid
                ):
                    raise ValueError("raw sync stage bytes changed")
        if _bounded_file(index_lock, 16 * 1024) != reservation:
            raise ValueError("Git index reservation changed")
        for name, expected in (
            ("next.index", (new_tree,)),
            ("previous.index", (old_tree, new_tree)),
        ):
            path = stage / name
            if os.path.lexists(path) and _custody_index(shadow, path) not in expected:
                raise ValueError("retained Git index changed")

    guard()
    if not _worktree_matches_transition(shadow, old, new, old_names, bundle_name):
        raise ValueError("raw sync worktree changed")
    for index, item in enumerate(files):
        destination = shadow / item["path"]
        backup, payload = stage / f"{index}.old", stage / f"{index}.new"
        guard()
        if os.path.lexists(destination):
            current = _raw_file_oid(shadow, destination)
            if current == item["new"]:
                continue
            if current != item["old"] or os.path.lexists(backup):
                raise ValueError("foreign raw sync destination")
            node = destination.lstat()
            move_file_between_owned_parents_exclusive(
                destination,
                backup,
                expected_source=(node.st_dev, node.st_ino, node.st_mode),
                expected_source_parent=parents[destination.parent],
                expected_destination_parent=parents[stage],
            )
            guard()
        if item["old"] is not None and (
            not os.path.lexists(backup) or _raw_file_oid(shadow, backup) != item["old"]
        ):
            raise ValueError("raw sync backup missing")
        if _raw_file_oid(shadow, payload) != item["new"]:
            raise ValueError("raw sync payload missing")
        node = payload.lstat()
        move_file_between_owned_parents_exclusive(
            payload,
            destination,
            expected_source=(node.st_dev, node.st_ino, node.st_mode),
            expected_source_parent=parents[stage],
            expected_destination_parent=parents[destination.parent],
        )
        guard()
        if _raw_file_oid(shadow, destination) != item["new"]:
            raise ValueError("raw sync published bytes changed")
    current_index = git / "index"
    previous_index, next_index = stage / "previous.index", stage / "next.index"
    if os.path.lexists(current_index):
        current = _custody_index(shadow, current_index)
        if current not in (old_tree, new_tree):
            raise ValueError("raw sync index changed")
        if current != new_tree:
            witness = native_file_digest(current_index, 8 * 1024 * 1024)
            node = current_index.lstat()
            move_file_between_owned_parents_exclusive(
                current_index,
                previous_index,
                expected_source=(node.st_dev, node.st_ino, node.st_mode),
                expected_source_parent=parents[git],
                expected_destination_parent=parents[stage],
            )
            if native_file_digest(previous_index, 8 * 1024 * 1024) != witness:
                raise ValueError("retained Git index bytes changed")
    if not os.path.lexists(current_index):
        if _custody_index(shadow, previous_index) not in (old_tree, new_tree):
            raise ValueError("retained Git index missing")
        if _custody_index(shadow, next_index) != new_tree:
            raise ValueError("prepared Git index missing")
        node = next_index.lstat()
        move_file_between_owned_parents_exclusive(
            next_index,
            current_index,
            expected_source=(node.st_dev, node.st_ino, node.st_mode),
            expected_source_parent=parents[stage],
            expected_destination_parent=parents[git],
        )
    guard()
    if _custody_index(shadow, current_index) != new_tree:
        raise ValueError("published Git index changed")
    node = index_lock.lstat()
    move_file_between_owned_parents_exclusive(
        index_lock,
        stage / "index.reservation.json",
        expected_source=(node.st_dev, node.st_ino, node.st_mode),
        expected_source_parent=parents[git],
        expected_destination_parent=parents[stage],
    )
    if _bounded_file(stage / "index.reservation.json", 16 * 1024) != reservation:
        raise ValueError("archived Git index reservation changed")


def _finish_pending_sync(shadow: Path, expected_plan: str) -> dict[str, object]:
    _require_shadow_git_directory(shadow)
    pending_path = shadow / ".git" / "literate-shadow.pending.json"
    try:
        pending_bytes = _bounded_file(pending_path, 16 * 1024)
        pending = json.loads(pending_bytes)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.pending_invalid", "Pending sync record is invalid"
        ) from exc
    if (
        not isinstance(pending, dict)
        or pending.get("schema") != "literate-ai/shadow-pending-sync@1"
        or not isinstance(pending.get("old"), str)
        or not isinstance(pending.get("new"), str)
        or pending.get("plan_identity") != expected_plan
        or not _HEX_COMMIT.fullmatch(pending["old"])
        or not _HEX_COMMIT.fullmatch(pending["new"])
        or not isinstance(pending.get("old_bundle_names"), list)
        or not 1 <= len(pending["old_bundle_names"]) <= _MAX_JOURNAL_EVENTS
        or not all(
            isinstance(name, str) and re.fullmatch(r"sha256-[0-9a-f]{64}\.bundle", name)
            for name in pending["old_bundle_names"]
        )
        or len(set(pending["old_bundle_names"])) != len(pending["old_bundle_names"])
    ):
        raise CliFailure("shadow.pending_invalid", "Pending sync record is invalid")
    old, new = pending["old"], pending["new"]
    if (
        _git(shadow, "symbolic-ref", "--short", "HEAD") != "main"
        or _git(shadow, "cat-file", "-t", new) != "commit"
        or _git(shadow, "rev-parse", f"{new}^@") != old
    ):
        raise CliFailure("shadow.pending_invalid", "Pending sync commit is invalid")
    changed = set(
        _git(
            shadow, "diff-tree", "--no-commit-id", "--name-only", "-r", old, new
        ).splitlines()
    )
    try:
        registry = json.loads(
            _committed_bytes(shadow, new, ".literate-shadow/registry.json")
        )
        journal = [
            json.loads(line)
            for line in _committed_bytes(
                shadow, new, ".literate-shadow/journal.jsonl"
            ).splitlines()
        ]
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.pending_invalid", "Pending registry or journal is invalid"
        ) from exc
    if not isinstance(registry, dict):
        raise CliFailure("shadow.pending_invalid", "Pending registry is invalid")
    bundle_name = registry.get("source_bundle")
    if (
        not isinstance(bundle_name, str)
        or not re.fullmatch(r"sha256-[0-9a-f]{64}\.bundle", bundle_name)
        or registry.get("source_bundle_identity")
        != f"sha256:{bundle_name[len('sha256-') : -len('.bundle')]}"
        or changed
        != {
            ".literate-shadow/registry.json",
            ".literate-shadow/journal.jsonl",
            f".literate-shadow/objects/{bundle_name}",
        }
        or not journal
        or not isinstance(journal[-1], dict)
        or journal[-1].get("operation") != "sync"
        or journal[-1].get("plan_identity") != expected_plan
        or journal[-1].get("source_bundle_identity")
        != registry.get("source_bundle_identity")
        or journal[-1].get("branches") != registry.get("branches")
    ):
        raise CliFailure("shadow.pending_invalid", "Pending commit content is invalid")
    current = _git(shadow, "rev-parse", "HEAD")
    if current not in {old, new}:
        raise CliFailure(
            "shadow.pending_conflict", "Shadow head changed outside the pending sync"
        )
    if current == old:
        if not _worktree_matches_old(shadow, old, pending["old_bundle_names"]):
            raise CliFailure(
                "shadow.pending_conflict",
                "Shadow worktree changed before sync publication",
            )
        _shadow_git(shadow, "update-ref", "refs/heads/main", new, old)
    try:
        if os.path.lexists(shadow / ".git" / "index.lock"):
            raise CliFailure(
                "shadow.pending_sync", "Finish the retained index publication"
            )
        state = status_shadow(argparse.Namespace(shadow=str(shadow)))
    except CliFailure:
        if not _worktree_matches_transition(
            shadow,
            old,
            new,
            pending["old_bundle_names"],
            bundle_name,
        ):
            raise CliFailure(
                "shadow.pending_conflict", "Shadow worktree has foreign changes"
            ) from None
        try:
            _materialize_raw_sync(
                shadow, old, new, pending["old_bundle_names"], bundle_name
            )
        except (OSError, ValueError) as exc:
            raise CliFailure(
                "shadow.pending_conflict",
                "Raw sync custody changed; retained evidence requires inspection",
            ) from exc
        state = status_shadow(argparse.Namespace(shadow=str(shadow)))
    if _bounded_file(pending_path, 16 * 1024) != pending_bytes:
        raise CliFailure("shadow.pending_conflict", "Pending sync record changed")
    archive = pending_path.with_name("literate-shadow.completed-" + new + ".json")
    node, parent = pending_path.lstat(), directory_node(pending_path.parent)
    try:
        move_file_between_owned_parents_exclusive(
            pending_path,
            archive,
            expected_source=(node.st_dev, node.st_ino, node.st_mode),
            expected_source_parent=parent,
            expected_destination_parent=parent,
        )
        if _bounded_file(archive, 16 * 1024) != pending_bytes:
            raise ValueError("archived pending bytes changed")
    except (OSError, ValueError) as exc:
        raise CliFailure(
            "shadow.pending_conflict", "Pending sync archive custody changed"
        ) from exc
    return {
        "schema": "literate-ai/shadow-sync-result@1",
        "shadow": str(shadow),
        "shadow_commit": state["shadow_commit"],
        "source_bundle_identity": state["source_bundle_identity"],
        "branches": state["branches"],
        "upstream_current": state["upstream_current"],
        "qualification": "unqualified",
    }


def apply_shadow_sync(args: argparse.Namespace) -> dict[str, object]:
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required", "Sync requires --acknowledge"
        )
    candidate = Path(args.shadow).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise CliFailure("shadow.root_invalid", "Shadow root must be a real directory")
    shadow = candidate.resolve(strict=True)
    _require_shadow_git_directory(shadow)
    try:
        with exclusive_cache_lock(
            shadow / ".git" / "literate-shadow.lock", timeout_seconds=0.1
        ):
            return _apply_shadow_sync_locked(args)
    except CacheLockError as exc:
        raise CliFailure(
            "shadow.pending_conflict", "Shadow write ownership is unavailable"
        ) from exc


def _apply_shadow_sync_locked(args: argparse.Namespace) -> dict[str, object]:
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required", "Sync requires --acknowledge"
        )
    candidate = Path(args.shadow).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise CliFailure("shadow.root_invalid", "Shadow root must be a real directory")
    shadow = candidate.resolve(strict=True)
    _require_shadow_git_directory(shadow)
    pending_path = shadow / ".git" / "literate-shadow.pending.json"
    if pending_path.exists():
        if not args.resume:
            raise CliFailure("shadow.pending_sync", "Resume the existing shadow sync")
        return _finish_pending_sync(shadow, args.expect_plan)
    if args.resume:
        raise CliFailure("shadow.pending_missing", "No shadow sync is pending")
    state = status_shadow(argparse.Namespace(shadow=str(shadow)))
    owned = shadow / ".literate-shadow"
    journal_bytes = _bounded_file(owned / "journal.jsonl", 1024 * 1024)
    events = [json.loads(line) for line in journal_bytes.splitlines()]
    if len(events) > 1 and events[-1].get("plan_identity") == args.expect_plan:
        return {
            "schema": "literate-ai/shadow-sync-result@1",
            "shadow": str(shadow),
            "shadow_commit": state["shadow_commit"],
            "source_bundle_identity": state["source_bundle_identity"],
            "branches": state["branches"],
            "upstream_current": state["upstream_current"],
            "qualification": "unqualified",
            "idempotent": True,
        }
    plan = plan_shadow_sync(args)
    if args.expect_plan != plan["plan_identity"]:
        raise CliFailure(
            "shadow.plan_stale", "Current sync state differs from the reviewed plan"
        )
    if all(item["change"] == "unchanged" for item in plan["branches"]):
        return {
            "schema": "literate-ai/shadow-sync-result@1",
            "shadow": str(shadow),
            "shadow_commit": state["shadow_commit"],
            "source_bundle_identity": state["source_bundle_identity"],
            "branches": state["branches"],
            "upstream_current": True,
            "qualification": "unqualified",
            "idempotent": True,
        }
    if len(events) >= _MAX_JOURNAL_EVENTS:
        raise CliFailure(
            "shadow.journal_unbounded", "Shadow journal event bound reached"
        )
    registry = json.loads(_bounded_file(owned / "registry.json", 64 * 1024))
    upstream = Path(str(plan["upstream"]))
    selected = [
        {"ref": item["ref"], "commit": item["commit"]} for item in plan["branches"]
    ]
    with tempfile.TemporaryDirectory(
        prefix=".shadow-sync-", dir=shadow.parent
    ) as temporary:
        stage = Path(temporary)
        bundle = stage / "source.bundle"
        source_repo = (
            _fetch_selected_refs(upstream, stage, plan["branches"], plan["forge"])
            if plan["source"] == "remote"
            else upstream
        )
        if plan["source"] == "remote":
            for item in plan["branches"]:
                previous = item["previous_commit"]
                if previous is not None:
                    _require_ancestor(source_repo, str(previous), str(item["commit"]))
        _create_bounded_bundle(
            source_repo, bundle, [str(item["ref"]) for item in selected]
        )
        observed = {}
        for line in _git(source_repo, "bundle", "list-heads", str(bundle)).splitlines():
            commit, separator, ref = line.partition(" ")
            if not separator or ref in observed:
                raise CliFailure(
                    "shadow.bundle_invalid", "Bundle head identity is invalid"
                )
            observed[ref] = commit
        if observed != {str(item["ref"]): str(item["commit"]) for item in selected}:
            raise CliFailure("shadow.plan_stale", "Upstream refs changed during sync")
        _git(source_repo, "bundle", "verify", str(bundle), timeout=90)
        if plan_shadow_sync(args)["plan_identity"] != args.expect_plan:
            raise CliFailure(
                "shadow.plan_stale", "Upstream or shadow changed during sync"
            )
        digest = _bounded_bundle_digest(bundle)
        name = f"sha256-{digest}.bundle"
        registry.update(
            branches=selected,
            source_bundle=name,
            source_bundle_identity=f"sha256:{digest}",
        )
        event = {
            "schema": "literate-ai/shadow-journal-event@1",
            "operation": "sync",
            "plan_identity": args.expect_plan,
            "previous_bundle_identity": state["source_bundle_identity"],
            "source_bundle_identity": f"sha256:{digest}",
            "branches": selected,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        registry_file = stage / "registry.json"
        journal_file = stage / "journal.jsonl"
        registry_file.write_bytes(_json_bytes(registry))
        journal_file.write_bytes(journal_bytes + _json_bytes(event))
        old = str(state["shadow_commit"])
        index = stage / "index"
        index_environment = {"GIT_INDEX_FILE": str(index)}
        _shadow_git(shadow, "read-tree", old, environment=index_environment)
        for relative, content in (
            (".literate-shadow/registry.json", registry_file),
            (".literate-shadow/journal.jsonl", journal_file),
            (f".literate-shadow/objects/{name}", bundle),
        ):
            oid = _shadow_git(
                shadow, "hash-object", "-w", "--no-filters", str(content), timeout=90
            )
            _shadow_git(
                shadow,
                "update-index",
                "--add",
                "--cacheinfo",
                f"100644,{oid},{relative}",
                environment=index_environment,
            )
        tree = _shadow_git(shadow, "write-tree", environment=index_environment)
        new = _shadow_git(
            shadow,
            "commit-tree",
            tree,
            "-p",
            old,
            "-m",
            "Synchronize upstream shadow refs",
            environment={
                "GIT_AUTHOR_NAME": "Literate AI Shadow",
                "GIT_AUTHOR_EMAIL": "shadow@literate-ai.invalid",
                "GIT_COMMITTER_NAME": "Literate AI Shadow",
                "GIT_COMMITTER_EMAIL": "shadow@literate-ai.invalid",
            },
        )
        pending = {
            "schema": "literate-ai/shadow-pending-sync@1",
            "old": old,
            "new": new,
            "plan_identity": args.expect_plan,
            "old_bundle_names": sorted(
                item.name for item in (owned / "objects").iterdir()
            ),
        }
        if plan_shadow_sync(args)["plan_identity"] != args.expect_plan:
            raise CliFailure(
                "shadow.plan_stale",
                "Upstream or shadow changed before sync publication",
            )
        try:
            with pending_path.open("xb") as pending_file:
                pending_file.write(_json_bytes(pending))
                pending_file.flush()
                os.fsync(pending_file.fileno())
        except FileExistsError as exc:
            raise CliFailure("shadow.pending_sync", "Another sync is pending") from exc
        return _finish_pending_sync(shadow, args.expect_plan)


def shadow_from_args(args: argparse.Namespace) -> dict[str, object]:
    """Dispatch parsed ``litai shadow`` subcommands."""
    if args.shadow_command in {"qualify", "repair", "reconcile"}:
        from .shadow_lifecycle import shadow_lifecycle_from_args

        return shadow_lifecycle_from_args(args)
    if args.shadow_command == "pr-plan":
        return plan_shadow_pr(args)
    if args.shadow_command == "pr-capture":
        return capture_shadow_pr(args)
    if args.shadow_command == "pr-status":
        return status_shadow_pr(args)
    if args.shadow_command == "pr-operations":
        return plan_shadow_pr_operations(args)
    if args.shadow_command == "pr-source-plan":
        return plan_shadow_pr_source(args)
    if args.shadow_command == "pr-source-stage":
        return stage_shadow_pr_source(args)
    if args.shadow_command == "pr-source-status":
        return status_shadow_pr_source(args)
    if args.shadow_command == "create":
        return create_shadow(args)
    if args.shadow_command == "status":
        return status_shadow(args)
    if args.shadow_command == "sync":
        if args.sync_command == "apply":
            return apply_shadow_sync(args)
        return plan_shadow_sync(args)
    return plan_shadow(args)


__all__ = [
    "add_shadow_parser",
    "apply_shadow_sync",
    "capture_shadow_pr",
    "create_shadow",
    "plan_shadow",
    "plan_shadow_pr",
    "plan_shadow_pr_operations",
    "plan_shadow_pr_source",
    "plan_shadow_sync",
    "shadow_from_args",
    "status_shadow_pr",
    "stage_shadow_pr_source",
    "status_shadow_pr_source",
    "status_shadow",
]
