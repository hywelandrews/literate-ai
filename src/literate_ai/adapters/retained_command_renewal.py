"""Reviewed post-adoption retained command renewal (ADR 0070).

Extends retained-harness readmission with an explicit, versioned command
selection without silently drifting commands, weakening authorization,
editing old receipts in place, or reinterpreting saved v1 plans.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.adapters.harness_inventory import (
    _MAKE_PROVISIONING_GOAL_NAMES,
    _MAKEFILES,
    HARNESS_INVENTORY_SCHEMA,
    HarnessBaselineError,
    _makefile_default_goal,
    _makefile_goal_is_help_only,
    _parse_makefile_goals,
    _require_not_environment_bound,
    classify_ci,
)
from literate_ai.adapters.harness_tree import capture_retained_source_scope
from literate_ai.adapters.retained_layout import ResolvedRetainedLayout
from literate_ai.contracts import ContentIdentity, canonical_identity
from literate_ai.projects import LoadedProject
from literate_ai.test_receipts import inspect_project_test_receipt

PLAN_SCHEMA_V1 = "literate-ai/retained-harness-readmission-plan@1"
PLAN_SCHEMA_V2 = "literate-ai/retained-harness-readmission-plan@2"
COMMAND_SELECTION_SCHEMA = "literate-ai/retained-command-renewal-selection@1"
RENEWABLE_PHASES = frozenset({"build", "test", "run", "package", "ci"})
EXECUTABLE_RENEWABLE_PHASES = frozenset({"build", "test", "package", "ci"})
_CANONICAL_PHASE_ORDER = ("build", "test", "run", "package", "ci")
_MAX_SELECTION_BYTES = 256 * 1024
_MAX_COMMAND_CHARS = 1024
_MAX_RECORD_BYTES = 16 * 1024 * 1024
_MAKE_EXECUTABLES = frozenset({"make", "gmake", "mingw32-make"})
_MAKE_DRY_RUN_LONG = frozenset({"--just-print", "--dry-run", "--recon"})
_MAKEFILE_INCLUDE_RE = re.compile(r"^\s*include\s+(.+)$")
_ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")

_V1_REQUIRED_KEYS = frozenset(
    {
        "schema",
        "project_id",
        "wrapper_component",
        "implementation",
        "conversion_authority",
        "old_documents",
        "old_inventory_identity",
        "new_inventory",
        "new_inventory_identity",
        "retained_stage_ids",
        "source_tree",
        "new_wrapper_identity",
        "new_shim_identities",
        "shim_authority_changes",
        "preserved_authority_inputs",
        "old_authority_identity",
        "new_policy",
        "new_default_flavor_selectors",
        "qualification",
        "commands_changed",
        "changes_required",
        "authority_review",
        "plan_identity",
    }
)
_V2_REQUIRED_KEYS = _V1_REQUIRED_KEYS | frozenset(
    {
        "command_renewal",
        "layout",
        "source_members",
        "writes",
        "execution_performed",
    }
)
_COMMAND_RENEWAL_REQUIRED_KEYS = frozenset(
    {
        "selection_schema",
        "selection",
        "selection_identity",
        "selection_source",
        "selection_file_identity",
        "owner",
        "detected_commands",
        "detected_findings",
        "old_commands",
        "proposed_commands",
        "replaced_phases",
        "retained_phases",
        "supporting_files",
        "working_directories",
        "prior_evidence_invalidated",
    }
)


class RetainedCommandRenewalError(RuntimeError):
    """A retained command renewal selection or read-back failed closed."""

    def __init__(self, code: str, message: str) -> None:
        self.code = f"retained_harness.{code}"
        self.message = message
        super().__init__(f"{self.code}: {message}")


def _fail(code: str, message: str) -> None:
    raise RetainedCommandRenewalError(code, message)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail("selection_invalid", f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _canonical_relative_path(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or not value:
        _fail("path_invalid", f"{label} must be a non-empty relative POSIX path")
    parsed = PurePosixPath(value)
    if (
        parsed.is_absolute()
        or parsed.as_posix() != value
        or ".." in parsed.parts
        or "\\" in value
        or ":" in value
        or any(ord(char) < 32 for char in value)
    ):
        _fail("path_invalid", f"noncanonical relative path for {label}: {value}")
    return value


def _consume_direct_file(
    path: Path,
    consume: Callable[[bytes], Any],
    *,
    maximum_bytes: int | None = None,
    label: str = "input",
) -> os.stat_result:
    """Read one direct regular file with descriptor-bound custody checks."""

    resolved = path.absolute()

    def signature(node: os.stat_result) -> tuple[int, ...]:
        return (
            node.st_dev,
            node.st_ino,
            node.st_size,
            node.st_mtime_ns,
            node.st_ctime_ns,
            node.st_mode,
        )

    try:
        require_safe_directory(resolved.parent)
        before = resolved.lstat()
        if stat_is_link_or_reparse(before) or not stat.S_ISREG(before.st_mode):
            _fail("unsafe_path", f"{label} must be a direct regular file")
        if maximum_bytes is not None and before.st_size > maximum_bytes:
            _fail("selection_invalid", f"{label} exceeds its byte limit")
        flags = os.O_RDONLY
        for name in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY", "O_CLOEXEC"):
            flags |= getattr(os, name, 0)
        descriptor = os.open(resolved, flags)
        try:
            opened = os.fstat(descriptor)
            named_sig, opened_sig = signature(before), signature(opened)
            require_safe_directory(resolved.parent)
            if (
                stat_is_link_or_reparse(opened)
                or not stat.S_ISREG(opened.st_mode)
                or opened_sig[:4] != named_sig[:4]
                or opened_sig[-1] != named_sig[-1]
                or signature(resolved.lstat()) != named_sig
            ):
                _fail("source_changed", f"{label} changed before reading")
            remaining = before.st_size + 1
            total = 0
            while remaining:
                chunk = os.read(descriptor, min(1024 * 1024, remaining))
                if not chunk:
                    break
                total += len(chunk)
                remaining -= len(chunk)
                if total > before.st_size:
                    _fail("source_changed", f"{label} grew while reading")
                consume(chunk)
            require_safe_directory(resolved.parent)
            if (
                total != before.st_size
                or signature(os.fstat(descriptor)) != opened_sig
                or signature(resolved.lstat()) != named_sig
            ):
                _fail("source_changed", f"{label} changed while reading")
        finally:
            os.close(descriptor)
    except RetainedCommandRenewalError:
        raise
    except (OSError, UnsafeFilesystemPathError) as exc:
        _fail("unsafe_path", f"{label} is unavailable or indirect: {exc}")
    return before


def _read_direct_bytes(path: Path, *, maximum_bytes: int, label: str) -> bytes:
    chunks: list[bytes] = []
    _consume_direct_file(path, chunks.append, maximum_bytes=maximum_bytes, label=label)
    return b"".join(chunks)


def _hash_direct_file(path: Path, *, label: str) -> tuple[str, os.stat_result]:
    digest = hashlib.sha256()
    before = _consume_direct_file(path, digest.update, label=label)
    return "sha256:" + digest.hexdigest(), before


def _direct_under(
    base: Path,
    relative: str,
    *,
    expect_dir: bool = False,
    label: str,
) -> Path:
    """Resolve one direct non-symlink path strictly under `base`."""

    canonical = _canonical_relative_path(relative, label=label)
    current = base
    try:
        require_safe_directory(base)
    except (OSError, UnsafeFilesystemPathError) as exc:
        _fail("unsafe_path", f"{label} base root is indirect or unavailable: {exc}")
    if canonical != ".":
        for part in PurePosixPath(canonical).parts:
            current = current / part
            try:
                node = current.lstat()
            except OSError:
                _fail("path_missing", f"{label} does not exist: {canonical}")
            if stat_is_link_or_reparse(node):
                _fail(
                    "unsafe_path",
                    f"{label} refuses indirect path traversal: {canonical}",
                )
            if stat.S_ISDIR(node.st_mode) and (
                (current / ".git").exists() or (current / ".git").is_symlink()
            ):
                _fail(
                    "unsupported_context",
                    f"{label} traverses a nested Git repository: {canonical}",
                )
    try:
        node = current.lstat()
    except OSError:
        _fail("path_missing", f"{label} does not exist: {canonical}")
    if stat_is_link_or_reparse(node):
        _fail("unsafe_path", f"{label} must not be a symlink: {canonical}")
    if expect_dir:
        if not stat.S_ISDIR(node.st_mode):
            _fail("command_cwd_invalid", f"{label} must be a directory: {canonical}")
    elif not stat.S_ISREG(node.st_mode):
        _fail(
            "command_evidence_invalid", f"{label} must be a regular file: {canonical}"
        )
    return current


def load_command_renewal_selection_file(
    path: Path,
) -> tuple[dict[str, Any], str]:
    """Read and strictly validate one versioned command-renewal selection file."""

    raw = _read_direct_bytes(
        path,
        maximum_bytes=_MAX_SELECTION_BYTES,
        label="command selection file",
    )
    file_identity = "sha256:" + hashlib.sha256(raw).hexdigest()
    try:
        value = json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        _fail("selection_invalid", f"invalid command-selection JSON: {exc}")
    selection = validate_command_renewal_selection_object(value)
    return selection, file_identity


def validate_command_renewal_selection_object(value: Any) -> dict[str, Any]:
    """Validate one parsed command-renewal selection dict, failing closed."""

    if not isinstance(value, dict):
        _fail("selection_invalid", "command selection must be one JSON object")
    if any(
        key in value
        for key in ("remove", "remove_phases", "removed_phases", "omit", "omit_phases")
    ):
        _fail(
            "phase_removal_unsupported",
            "removing or omitting an admitted phase is unsupported by command renewal",
        )
    expected_top = {"schema", "owner", "commands"}
    if set(value) != expected_top:
        _fail(
            "selection_invalid",
            "command selection requires exactly: commands, owner, schema",
        )
    if value["schema"] != COMMAND_SELECTION_SCHEMA:
        _fail(
            "selection_invalid",
            f"command selection requires schema {COMMAND_SELECTION_SCHEMA}",
        )
    owner = _canonical_relative_path(value["owner"], label="owner")
    raw_commands = value["commands"]
    if not isinstance(raw_commands, list) or not raw_commands:
        _fail(
            "selection_invalid",
            "command selection requires at least one explicit command",
        )
    normalized_commands: list[dict[str, str]] = []
    seen_phases: set[str] = set()
    for raw_item in raw_commands:
        if not isinstance(raw_item, dict):
            _fail("selection_invalid", "each command entry must be one JSON object")
        if any(key in raw_item for key in ("remove", "omit", "delete", "disabled")):
            _fail(
                "phase_removal_unsupported",
                "removing an admitted phase is unsupported by command renewal",
            )
        if set(raw_item) != {"id", "command", "cwd", "evidence"}:
            _fail(
                "selection_invalid",
                "command entry requires exactly: command, cwd, evidence, id",
            )
        phase = raw_item["id"]
        if not isinstance(phase, str) or phase not in RENEWABLE_PHASES:
            _fail(
                "command_invalid",
                "command id must be one of: build, test, run, package, ci",
            )
        if phase in seen_phases:
            _fail(
                "duplicate_phase",
                f"duplicate phase in command selection: {phase}",
            )
        seen_phases.add(phase)
        command = raw_item["command"]
        if command is None or (isinstance(command, str) and not command.strip()):
            _fail(
                "phase_removal_unsupported",
                f"empty or null command cannot remove phase '{phase}'",
            )
        if not isinstance(command, str):
            _fail("command_invalid", f"command for phase '{phase}' must be a string")
        if any(char in command for char in ("\n", "\r", "\x00")):
            _fail(
                "command_invalid",
                f"command for phase '{phase}' must be a single line without NUL",
            )
        normalized = command.strip()
        if len(normalized) > _MAX_COMMAND_CHARS:
            _fail(
                "command_invalid",
                f"command for phase '{phase}' exceeds {_MAX_COMMAND_CHARS} characters",
            )
        cwd = _canonical_relative_path(raw_item["cwd"], label=f"{phase}.cwd")
        evidence = _canonical_relative_path(
            raw_item["evidence"], label=f"{phase}.evidence"
        )
        normalized_commands.append(
            {
                "id": phase,
                "command": normalized,
                "cwd": cwd,
                "evidence": evidence,
            }
        )
    return {
        "schema": COMMAND_SELECTION_SCHEMA,
        "owner": owner,
        "commands": normalized_commands,
    }


def _infer_cli_evidence(
    phase: str,
    command: str,
    *,
    implementation: Path,
    old_inventory: dict[str, Any],
) -> str:
    """Resolve one direct regular-file evidence path for a CLI renewal flag."""

    segments = _split_shell_segments(command, phase=phase)
    for segment in segments:
        executable_index = _segment_executable_index(segment)
        if executable_index is None:
            continue
        executable = Path(segment[executable_index]).name
        if executable in _MAKE_EXECUTABLES:
            makefile_name, _goals, _dir = _parse_make_segment(
                segment[executable_index + 1 :], phase=phase
            )
            if makefile_name is not None:
                _direct_under(
                    implementation,
                    makefile_name,
                    expect_dir=False,
                    label=f"{phase}.evidence",
                )
                return _canonical_relative_path(
                    makefile_name, label=f"{phase}.evidence"
                )
            for candidate in _MAKEFILES:
                candidate_path = implementation / candidate
                if candidate_path.is_file() and not candidate_path.is_symlink():
                    return candidate
    old_stages = old_inventory.get("stages")
    if isinstance(old_stages, list):
        for stage in old_stages:
            if isinstance(stage, dict) and stage.get("id") == phase:
                evidence = stage.get("evidence")
                if isinstance(evidence, str) and evidence and evidence != ".":
                    candidate_path = implementation / evidence
                    if candidate_path.is_file() and not candidate_path.is_symlink():
                        return evidence
        for stage in old_stages:
            if isinstance(stage, dict):
                evidence = stage.get("evidence")
                if isinstance(evidence, str) and evidence and evidence != ".":
                    candidate_path = implementation / evidence
                    if candidate_path.is_file() and not candidate_path.is_symlink():
                        return evidence
    for candidate in _MAKEFILES:
        candidate_path = implementation / candidate
        if candidate_path.is_file() and not candidate_path.is_symlink():
            return candidate
    _fail(
        "command_evidence_invalid",
        f"cannot infer direct evidence file for phase '{phase}'; "
        "use --command-selection with explicit evidence",
    )
    raise AssertionError


def build_cli_command_renewal_selection(
    raw_specs: tuple[str, ...],
    *,
    owner: str,
    implementation: Path,
    old_inventory: dict[str, Any],
) -> dict[str, Any]:
    """Parse repeatable CLI `PHASE=COMMAND` overrides into a canonical v1 selection."""

    if not raw_specs:
        _fail("selection_invalid", "at least one --renew-command is required")
    commands: list[dict[str, str]] = []
    seen: set[str] = set()
    for spec in raw_specs:
        if not isinstance(spec, str) or "=" not in spec:
            _fail(
                "selection_invalid",
                "--renew-command requires PHASE=COMMAND syntax",
            )
        phase, raw_command = spec.split("=", 1)
        phase = phase.strip()
        if phase not in RENEWABLE_PHASES:
            _fail(
                "command_invalid",
                "command id must be one of: build, test, run, package, ci",
            )
        if phase in seen:
            _fail("duplicate_phase", f"duplicate phase in command selection: {phase}")
        seen.add(phase)
        if not raw_command.strip():
            _fail(
                "phase_removal_unsupported",
                f"empty command cannot remove phase '{phase}'",
            )
        if any(char in raw_command for char in ("\n", "\r", "\x00")):
            _fail(
                "command_invalid",
                f"command for phase '{phase}' must be a single line without NUL",
            )
        normalized = raw_command.strip()
        evidence = _infer_cli_evidence(
            phase,
            normalized,
            implementation=implementation,
            old_inventory=old_inventory,
        )
        commands.append(
            {
                "id": phase,
                "command": normalized,
                "cwd": ".",
                "evidence": evidence,
            }
        )
    return validate_command_renewal_selection_object(
        {
            "schema": COMMAND_SELECTION_SCHEMA,
            "owner": owner,
            "commands": commands,
        }
    )


def _split_shell_segments(command: str, *, phase: str) -> list[list[str]]:
    """Split a single-line shell command into operator-delimited command segments."""

    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError as exc:
        _fail(
            "command_invalid",
            f"command for phase '{phase}' has invalid shell syntax: {exc}",
        )
    if not tokens:
        _fail(
            "command_invalid",
            f"command for phase '{phase}' must include an executable",
        )
    segments: list[list[str]] = []
    current: list[str] = []
    operators = {"&&", "||", ";", "|", "&"}
    for token in tokens:
        if token in operators:
            if not current:
                _fail(
                    "command_invalid",
                    f"command for phase '{phase}' has malformed operator '{token}'",
                )
            segments.append(current)
            current = []
        else:
            current.append(token)
    if not current:
        _fail(
            "command_invalid",
            f"command for phase '{phase}' ends with a trailing shell operator",
        )
    segments.append(current)
    return segments


def _segment_executable_index(segment: list[str]) -> int | None:
    """Locate the effective executable token, skipping env and VAR=VAL prefixes."""

    index = 0
    while index < len(segment):
        token = segment[index]
        if _ENV_ASSIGNMENT_RE.match(token):
            index += 1
            continue
        if Path(token).name == "env":
            index += 1
            while index < len(segment) and (
                segment[index].startswith("-")
                or _ENV_ASSIGNMENT_RE.match(segment[index])
            ):
                index += 1
            continue
        return index
    return None


def _parse_make_segment(
    args: list[str], *, phase: str
) -> tuple[str | None, tuple[str, ...], str | None]:
    """Inspect GNU Make argv without executing Make; reject dry-run/unsafe flags."""

    makefile: str | None = None
    directory: str | None = None
    goals: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        if token in _MAKE_DRY_RUN_LONG:
            _fail(
                "command_invalid",
                f"phase '{phase}' must not use Make dry-run flag '{token}'",
            )
        if token in {"-f", "--file", "--makefile"}:
            if index + 1 >= len(args):
                _fail(
                    "command_invalid",
                    f"phase '{phase}' Make flag '{token}' requires a Makefile path",
                )
            makefile = args[index + 1]
            index += 2
            continue
        if token.startswith("--file=") or token.startswith("--makefile="):
            makefile = token.split("=", 1)[1]
            index += 1
            continue
        if token in {"-C", "--directory"}:
            if index + 1 >= len(args):
                _fail(
                    "command_invalid",
                    f"phase '{phase}' Make flag '{token}' requires a directory",
                )
            directory = args[index + 1]
            index += 2
            continue
        if token.startswith("--directory="):
            directory = token.split("=", 1)[1]
            index += 1
            continue
        if token.startswith("-") and not token.startswith("--") and len(token) > 1:
            short_flags = token[1:]
            cursor = 0
            while cursor < len(short_flags):
                flag = short_flags[cursor]
                if flag == "n":
                    _fail(
                        "command_invalid",
                        f"phase '{phase}' must not use Make dry-run flag '-n'",
                    )
                if flag == "f":
                    remainder = short_flags[cursor + 1 :]
                    if remainder:
                        makefile = remainder
                    elif index + 1 < len(args):
                        index += 1
                        makefile = args[index]
                    else:
                        _fail(
                            "command_invalid",
                            f"phase '{phase}' Make flag '-f' requires a Makefile path",
                        )
                    break
                if flag == "C":
                    remainder = short_flags[cursor + 1 :]
                    if remainder:
                        directory = remainder
                    elif index + 1 < len(args):
                        index += 1
                        directory = args[index]
                    else:
                        _fail(
                            "command_invalid",
                            f"phase '{phase}' Make flag '-C' requires a directory",
                        )
                    break
                cursor += 1
            index += 1
            continue
        if token.startswith("-"):
            index += 1
            continue
        if "=" in token:
            index += 1
            continue
        goals.append(token)
        index += 1
    return makefile, tuple(goals), directory


def _transitive_provisioning_goal(
    declared: dict[str, dict[str, list[str]]], goal: str
) -> str | None:
    """Return the first provisioning target reachable from `goal`, if any."""

    seen: set[str] = set()
    pending = [goal]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        if current.lower() in _MAKE_PROVISIONING_GOAL_NAMES:
            return current
        entry = declared.get(current)
        if entry is not None:
            pending.extend(entry["prereqs"])
    return None


def _validate_make_segment(
    segment: list[str],
    *,
    phase: str,
    implementation: Path,
    cwd_relative: str,
) -> list[str]:
    """Validate one Make invocation segment and return referenced Makefile paths."""

    makefile_arg, goals, make_dir = _parse_make_segment(segment[1:], phase=phase)
    effective_cwd = cwd_relative
    if make_dir is not None:
        sub = _canonical_relative_path(make_dir, label=f"{phase}.make_directory")
        combined = (
            sub if cwd_relative == "." else PurePosixPath(cwd_relative, sub).as_posix()
        )
        _direct_under(
            implementation,
            combined,
            expect_dir=True,
            label=f"{phase}.make_directory",
        )
        effective_cwd = combined
    cwd_root = _direct_under(
        implementation, effective_cwd, expect_dir=True, label=f"{phase}.cwd"
    )
    if makefile_arg is not None:
        mf_rel = _canonical_relative_path(makefile_arg, label=f"{phase}.makefile")
        full_rel = (
            mf_rel
            if effective_cwd == "."
            else PurePosixPath(effective_cwd, mf_rel).as_posix()
        )
        makefile_path = _direct_under(
            implementation,
            full_rel,
            expect_dir=False,
            label=f"{phase}.makefile",
        )
    else:
        found: str | None = None
        for candidate in _MAKEFILES:
            candidate_rel = (
                candidate
                if effective_cwd == "."
                else PurePosixPath(effective_cwd, candidate).as_posix()
            )
            candidate_path = cwd_root / candidate
            if candidate_path.exists() or candidate_path.is_symlink():
                _direct_under(
                    implementation,
                    candidate_rel,
                    expect_dir=False,
                    label=f"{phase}.makefile",
                )
                found = candidate_rel
                break
        if found is None:
            _fail(
                "supporting_file_missing",
                f"phase '{phase}' invokes Make without an existing Makefile in "
                f"'{effective_cwd}'",
            )
        full_rel = found
        makefile_path = _direct_under(
            implementation, full_rel, expect_dir=False, label=f"{phase}.makefile"
        )
    make_text = _read_direct_bytes(
        makefile_path,
        maximum_bytes=_MAX_RECORD_BYTES,
        label=f"{phase}.makefile",
    ).decode("utf-8", errors="replace")
    declared = _parse_makefile_goals(make_text)
    if not goals:
        default_goal = _makefile_default_goal(make_text)
        if default_goal is not None and _makefile_goal_is_help_only(
            make_text, default_goal
        ):
            _fail(
                "help_only_command",
                f"phase '{phase}' invokes help-only default Make target "
                f"'{default_goal}'",
            )
        if default_goal is not None:
            prov = _transitive_provisioning_goal(declared, default_goal)
            if prov is not None:
                _fail(
                    "provisioning_target_forbidden",
                    f"phase '{phase}' default target reaches provisioning target "
                    f"'{prov}'",
                )
    else:
        for goal in goals:
            if goal not in declared:
                _fail(
                    "unknown_build_target",
                    f"phase '{phase}' names undeclared Make target '{goal}' in "
                    f"{full_rel}",
                )
            if _makefile_goal_is_help_only(make_text, goal):
                _fail(
                    "help_only_command",
                    f"phase '{phase}' invokes help-only Make target '{goal}'",
                )
            prov = _transitive_provisioning_goal(declared, goal)
            if prov is not None:
                _fail(
                    "provisioning_target_forbidden",
                    f"phase '{phase}' must not invoke provisioning target '{prov}'",
                )
    supporting = [full_rel]
    for raw_line in make_text.splitlines():
        match = _MAKEFILE_INCLUDE_RE.match(raw_line.split("#", 1)[0])
        if match is None:
            continue
        for included in match.group(1).split():
            if "$" in included or "*" in included or "?" in included:
                continue
            try:
                inc_rel = _canonical_relative_path(
                    included, label=f"{phase}.makefile_include"
                )
            except RetainedCommandRenewalError:
                continue
            combined_inc = (
                inc_rel
                if effective_cwd == "."
                else PurePosixPath(effective_cwd, inc_rel).as_posix()
            )
            inc_path = implementation.joinpath(*PurePosixPath(combined_inc).parts)
            if inc_path.is_file() and not inc_path.is_symlink():
                supporting.append(combined_inc)
    return supporting


def validate_renewal_owner(
    root: Path,
    layout: ResolvedRetainedLayout,
    owner: str,
) -> dict[str, Any]:
    """Bind the selection owner to the project's retained wrapper or Component."""

    canonical_owner = _canonical_relative_path(owner, label="owner")
    from literate_ai.projects import ProjectConfigurationStore

    fw_ctx = ProjectConfigurationStore.context(root)
    fw_prefix = "litai/" if fw_ctx.framework_root != root else ""
    if (
        fw_prefix
        and not canonical_owner.startswith(fw_prefix)
        and canonical_owner.startswith("components/")
    ):
        canonical_owner = f"{fw_prefix}{canonical_owner}"
    monorepo_installation = fw_ctx.framework_path(
        ".literate/monorepo-components/installation.json"
    )
    if monorepo_installation.exists() or monorepo_installation.is_symlink():
        from literate_ai.adapters.monorepo_adoption import MonorepoAdoptionError
        from literate_ai.adapters.monorepo_components import (
            check_installed_monorepo_components,
        )

        try:
            installation = check_installed_monorepo_components(root)
        except (MonorepoAdoptionError, OSError, ValueError) as exc:
            _fail(
                "unsupported_context",
                f"installed monorepo Component custody is invalid: {exc}",
            )
        components = list(installation["components"])
        refined_owners = {f"{fw_prefix}components/{name}" for name in components}
        if canonical_owner == layout.wrapper_component and len(components) > 1:
            _fail(
                "owner_ambiguous",
                "wrapper owner is ambiguous across multiple refined Components: "
                + ", ".join(sorted(refined_owners)),
            )
        if canonical_owner not in refined_owners and (
            canonical_owner != layout.wrapper_component
        ):
            _fail(
                "owner_invalid",
                f"selected owner '{canonical_owner}' does not match any installed "
                "retained Component",
            )
        _fail(
            "unsupported_context",
            "refined multi-component bundle renewal requires dedicated Component "
            "bundle renewal rather than single-wrapper readmission",
        )
    if canonical_owner != layout.wrapper_component:
        _fail(
            "owner_invalid",
            f"selected owner '{canonical_owner}' does not match retained wrapper "
            f"'{layout.wrapper_component}'",
        )
    return {
        "owner": canonical_owner,
        "kind": "retained-wrapper",
        "wrapper_component": layout.wrapper_component,
        "implementation": layout.implementation_directory,
    }


def validate_renewal_commands(
    selection: dict[str, Any],
    *,
    implementation: Path,
    captured_paths: set[str],
) -> tuple[list[dict[str, str]], list[str], list[dict[str, str]]]:
    """Validate every selected command, cwd, evidence, and Make target."""

    validated: list[dict[str, str]] = []
    supporting_paths: set[str] = set()
    working_directories: list[dict[str, str]] = []
    for entry in selection["commands"]:
        phase = entry["id"]
        command = entry["command"]
        cwd = entry["cwd"]
        evidence = entry["evidence"]
        cwd_path = _direct_under(
            implementation, cwd, expect_dir=True, label=f"{phase}.cwd"
        )
        _direct_under(
            implementation, evidence, expect_dir=False, label=f"{phase}.evidence"
        )
        if evidence not in captured_paths:
            _fail(
                "command_evidence_invalid",
                f"evidence for phase '{phase}' is outside owned retained source: "
                f"{evidence}",
            )
        try:
            _require_not_environment_bound(command, cwd_path)
        except HarnessBaselineError as exc:
            _fail("environment_bound_command", exc.message)
        segments = _split_shell_segments(command, phase=phase)
        for segment in segments:
            exec_index = _segment_executable_index(segment)
            if exec_index is None:
                _fail(
                    "command_invalid",
                    f"command segment for phase '{phase}' lacks an executable",
                )
            executable = Path(segment[exec_index]).name
            if executable in _MAKE_EXECUTABLES:
                make_supporting = _validate_make_segment(
                    segment[exec_index:],
                    phase=phase,
                    implementation=implementation,
                    cwd_relative=cwd,
                )
                supporting_paths.update(make_supporting)
        supporting_paths.add(evidence)
        working_directories.append(
            {
                "phase": phase,
                "cwd": cwd,
            }
        )
        validated.append(dict(entry))
    return validated, sorted(supporting_paths), working_directories


def capture_supporting_files(
    implementation: Path,
    paths: list[str],
) -> list[dict[str, str]]:
    """Digest-bind every supporting build/evidence file with direct custody."""

    bound: list[dict[str, str]] = []
    for relative in sorted(set(paths)):
        canonical = _canonical_relative_path(relative, label="supporting file")
        target = _direct_under(
            implementation, canonical, expect_dir=False, label="supporting file"
        )
        identity, _ = _hash_direct_file(target, label=f"supporting file {canonical}")
        bound.append({"path": canonical, "identity": identity})
    return bound


def capture_source_members(
    implementation: Path,
    paths: list[str],
) -> list[dict[str, Any]]:
    """Digest-bind every captured retained source member and its executable bit."""

    members: list[dict[str, Any]] = []
    for relative in sorted(set(paths)):
        canonical = _canonical_relative_path(relative, label="source member")
        target = _direct_under(
            implementation, canonical, expect_dir=False, label="source member"
        )
        identity, before = _hash_direct_file(target, label=f"source member {canonical}")
        after = target.lstat()
        if any(
            getattr(before, field) != getattr(after, field)
            for field in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_mode")
        ):
            _fail(
                "source_changed",
                f"source changed during planning: {canonical}",
            )
        members.append(
            {
                "path": canonical,
                "identity": identity,
                "executable": bool(before.st_mode & 0o111),
            }
        )
    return members


def describe_detected_commands(
    detected_inventory: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Project detected commands, their origins, and explicit coverage caveat."""

    findings = [
        dict(item)
        for item in detected_inventory.get("findings", ())
        if isinstance(item, dict)
    ]
    findings_by_path: dict[str, list[dict[str, Any]]] = {}
    for item in findings:
        path = item.get("path")
        if isinstance(path, str):
            findings_by_path.setdefault(path, []).append(item)
    detected_commands: list[dict[str, Any]] = []
    for stage in detected_inventory.get("stages", ()):
        if not isinstance(stage, dict) or not isinstance(stage.get("id"), str):
            continue
        evidence = str(stage.get("evidence", ""))
        origins = [
            str(item.get("detector_id", "unknown"))
            for item in findings_by_path.get(evidence, ())
            if isinstance(item.get("detector_id"), str)
        ]
        detected_commands.append(
            {
                "id": stage["id"],
                "command": str(stage.get("command", "")),
                "cwd": str(stage.get("cwd", ".")),
                "evidence": evidence,
                "origins": origins or ["detector.unspecified"],
                "compilation_coverage": "unknown",
            }
        )
    return detected_commands, findings


def describe_prior_test_receipt(
    project: LoadedProject,
    *,
    validated_authority_identity: ContentIdentity,
) -> dict[str, Any]:
    """Observe existing test receipt state strictly read-only without mutation."""

    relative = project.definition.test_receipt
    if relative is None:
        return {
            "configured": False,
            "path": None,
            "present": False,
            "bytes_identity": None,
            "state_before": "unconfigured",
            "will_become_stale": False,
            "preserved_in_place": True,
        }
    target = project.root.joinpath(*PurePosixPath(relative).parts)
    present = target.exists() and not target.is_symlink() and target.is_file()
    bytes_identity: str | None = None
    if target.is_symlink():
        _fail(
            "unsafe_path", f"configured test receipt must not be a symlink: {relative}"
        )
    if present:
        bytes_identity, _ = _hash_direct_file(target, label="prior test receipt")
    try:
        inspected = inspect_project_test_receipt(
            project, project_revision_identity=validated_authority_identity
        )
        state_before = str(inspected.get("state", "unknown"))
    except Exception:
        state_before = "unverified"
    return {
        "configured": True,
        "path": relative,
        "present": present,
        "bytes_identity": bytes_identity,
        "state_before": state_before,
        "will_become_stale": present,
        "preserved_in_place": True,
    }


def apply_command_renewal_to_inventory(
    old_inventory: dict[str, Any],
    detected_inventory: dict[str, Any],
    *,
    selection: dict[str, Any],
    selection_identity: str,
    retained_stage_ids: tuple[str, ...],
    implementation: Path,
) -> tuple[
    dict[str, Any],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[str],
]:
    """Produce renewed inventory while retaining every unselected admitted phase."""

    raw_old_stages = old_inventory.get("stages")
    if not isinstance(raw_old_stages, list):
        _fail("inventory_invalid", "current harness inventory has no stage list")
    overrides = {item["id"]: dict(item) for item in selection["commands"]}
    for stage_id in retained_stage_ids:
        if stage_id in overrides or stage_id.split(".", 1)[0] in overrides:
            _fail(
                "selection_conflict",
                f"stage '{stage_id}' cannot be both retained and renewed",
            )
    old_stages_list: list[dict[str, Any]] = []
    old_by_id: dict[str, dict[str, Any]] = {}
    extra_supporting: set[str] = set()
    for raw_stage in raw_old_stages:
        if not isinstance(raw_stage, dict) or not isinstance(raw_stage.get("id"), str):
            _fail(
                "inventory_invalid",
                "current harness inventory contains an invalid stage",
            )
        stage = dict(raw_stage)
        stage_id = stage["id"]
        old_stages_list.append(stage)
        old_by_id[stage_id] = stage
        if stage_id not in overrides:
            evidence = stage.get("evidence")
            cwd = stage.get("cwd", ".")
            if not isinstance(evidence, str) or not evidence:
                _fail("inventory_invalid", f"retained stage lacks evidence: {stage_id}")
            if not isinstance(cwd, str) or not cwd:
                _fail("inventory_invalid", f"retained stage lacks cwd: {stage_id}")
            _direct_under(
                implementation, cwd, expect_dir=True, label=f"retained {stage_id}.cwd"
            )
            if evidence != ".":
                _direct_under(
                    implementation,
                    evidence,
                    expect_dir=False,
                    label=f"retained {stage_id}.evidence",
                )
                extra_supporting.add(evidence)
    for stage_id in retained_stage_ids:
        if stage_id not in old_by_id:
            _fail(
                "stage_not_admitted",
                f"retained stage is not present in the current inventory: {stage_id}",
            )

    merged_stages: list[dict[str, Any]] = []
    emitted: set[str] = set()
    retained_phases: list[dict[str, Any]] = []
    replaced_phases: list[dict[str, Any]] = []

    for old_stage in old_stages_list:
        stage_id = old_stage["id"]
        if stage_id in overrides:
            replacement = {
                **overrides[stage_id],
                "cost": str(old_stage.get("cost") or "host-heavy"),
            }
            merged_stages.append(replacement)
            emitted.add(stage_id)
            replaced_phases.append(
                {
                    "id": stage_id,
                    "old": {
                        "id": stage_id,
                        "command": old_stage.get("command"),
                        "cwd": old_stage.get("cwd", "."),
                        "evidence": old_stage.get("evidence"),
                    },
                    "proposed": {
                        "id": stage_id,
                        "command": replacement["command"],
                        "cwd": replacement["cwd"],
                        "evidence": replacement["evidence"],
                    },
                    "compilation_coverage_note": (
                        "Command spelling and exit status alone do not prove "
                        "compilation or artifact coverage."
                    ),
                }
            )
        else:
            merged_stages.append(dict(old_stage))
            emitted.add(stage_id)
            retained_phases.append(
                {
                    "id": stage_id,
                    "command": old_stage.get("command"),
                    "cwd": old_stage.get("cwd", "."),
                    "evidence": old_stage.get("evidence"),
                }
            )

    for phase in _CANONICAL_PHASE_ORDER:
        if phase in overrides and phase not in emitted:
            added = {**overrides[phase], "cost": "host-heavy"}
            merged_stages.append(added)
            emitted.add(phase)
            replaced_phases.append(
                {
                    "id": phase,
                    "old": None,
                    "proposed": {
                        "id": phase,
                        "command": added["command"],
                        "cwd": added["cwd"],
                        "evidence": added["evidence"],
                    },
                    "compilation_coverage_note": (
                        "Command spelling and exit status alone do not prove "
                        "compilation or artifact coverage."
                    ),
                }
            )

    commands = {
        stage["id"]: {
            key: value
            for key, value in stage.items()
            if key in {"command", "cost", "cwd", "evidence", "id"}
        }
        for stage in merged_stages
        if "." not in stage["id"]
    }
    findings = [
        dict(item)
        for item in detected_inventory.get("findings", ())
        if isinstance(item, dict)
    ]
    detected_by_phase = {
        stage["id"]: stage.get("command")
        for stage in detected_inventory.get("stages", ())
        if isinstance(stage, dict) and isinstance(stage.get("id"), str)
    }
    for entry in selection["commands"]:
        phase = entry["id"]
        findings.append(
            {
                "detector_id": "baseline.reviewed-command-renewal",
                "path": entry["evidence"],
                "detail": (
                    f"Command renewal {selection_identity} selects {phase}: "
                    f"{entry['command']!r} at {entry['cwd']!r}; "
                    f"detected command: {detected_by_phase.get(phase)!r}. "
                    "Command spelling and exit status alone do not prove "
                    "compilation coverage."
                ),
            }
        )
    required_paths = tuple(
        sorted(
            {
                stage["evidence"]
                for stage in merged_stages
                if isinstance(stage.get("evidence"), str)
                and stage["evidence"]
                and stage["evidence"] != "."
            }
        )
    )
    source_scope = capture_retained_source_scope(
        implementation,
        required_paths=required_paths,
    )
    new_inventory: dict[str, Any] = {
        "schema": HARNESS_INVENTORY_SCHEMA,
        "findings": findings,
        "commands": commands,
        "stages": merged_stages,
        "ci": classify_ci(findings, commands),
        "source_scope": source_scope,
    }
    if "workspace_links" in old_inventory:
        new_inventory["workspace_links"] = old_inventory["workspace_links"]
    old_commands_map = {
        stage["id"]: {
            key: value
            for key, value in stage.items()
            if key in {"command", "cost", "cwd", "evidence", "id"}
        }
        for stage in old_stages_list
    }
    proposed_commands_map = {
        stage["id"]: {
            key: value
            for key, value in stage.items()
            if key in {"command", "cost", "cwd", "evidence", "id"}
        }
        for stage in merged_stages
    }
    return (
        new_inventory,
        old_commands_map,
        proposed_commands_map,
        sorted(replaced_phases, key=lambda item: item["id"]),
        sorted(retained_phases, key=lambda item: item["id"]),
        sorted(extra_supporting),
    )


def validate_retained_harness_readmission_plan(
    document: Any,
) -> dict[str, Any]:
    """Read back and validate a saved v1/v2 readmission plan strictly."""

    if not isinstance(document, dict):
        _fail("plan_invalid", "readmission plan must be one JSON object")
    schema = document.get("schema")
    if schema == PLAN_SCHEMA_V1:
        if "command_renewal" in document:
            _fail(
                "plan_invalid",
                "v1 readmission plan must not contain v2 command_renewal fields",
            )
        missing = _V1_REQUIRED_KEYS - set(document)
        if missing:
            _fail(
                "plan_invalid",
                "v1 readmission plan is missing required fields: "
                + ", ".join(sorted(missing)),
            )
    elif schema == PLAN_SCHEMA_V2:
        missing = _V2_REQUIRED_KEYS - set(document)
        if missing:
            _fail(
                "plan_invalid",
                "v2 readmission plan is missing required fields: "
                + ", ".join(sorted(missing)),
            )
        renewal = document.get("command_renewal")
        if not isinstance(renewal, dict):
            _fail("plan_invalid", "v2 command_renewal must be an object")
        missing_renewal = _COMMAND_RENEWAL_REQUIRED_KEYS - set(renewal)
        if missing_renewal:
            _fail(
                "plan_invalid",
                "v2 command_renewal is missing required fields: "
                + ", ".join(sorted(missing_renewal)),
            )
        if renewal.get("selection_schema") != COMMAND_SELECTION_SCHEMA:
            _fail(
                "plan_invalid",
                f"v2 command_renewal requires {COMMAND_SELECTION_SCHEMA}",
            )
        validated_selection = validate_command_renewal_selection_object(
            renewal.get("selection")
        )
        if canonical_identity(validated_selection).uri != renewal.get(
            "selection_identity"
        ):
            _fail(
                "plan_invalid",
                "v2 command_renewal selection_identity does not match selection",
            )
    else:
        _fail(
            "plan_invalid",
            f"unsupported readmission plan schema: {schema!r}",
        )
    plan_identity = document.get("plan_identity")
    if not isinstance(plan_identity, str) or not plan_identity.startswith("sha256:"):
        _fail("plan_invalid", "readmission plan requires a canonical sha256 identity")
    body = {key: value for key, value in document.items() if key != "plan_identity"}
    computed = canonical_identity(body).uri
    if computed != plan_identity:
        _fail(
            "plan_invalid",
            "readmission plan_identity does not match canonical plan contents",
        )
    return document


def load_retained_harness_readmission_record(path: Path) -> dict[str, Any]:
    """Read back and validate one persisted readmission history JSON file."""

    raw = _read_direct_bytes(
        path,
        maximum_bytes=_MAX_RECORD_BYTES,
        label="readmission history record",
    )
    try:
        document = json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        _fail("plan_invalid", f"invalid readmission record JSON: {exc}")
    return validate_retained_harness_readmission_plan(document)


__all__ = [
    "COMMAND_SELECTION_SCHEMA",
    "EXECUTABLE_RENEWABLE_PHASES",
    "PLAN_SCHEMA_V1",
    "PLAN_SCHEMA_V2",
    "RENEWABLE_PHASES",
    "RetainedCommandRenewalError",
    "apply_command_renewal_to_inventory",
    "build_cli_command_renewal_selection",
    "capture_source_members",
    "capture_supporting_files",
    "describe_detected_commands",
    "describe_prior_test_receipt",
    "load_command_renewal_selection_file",
    "load_retained_harness_readmission_record",
    "validate_command_renewal_selection_object",
    "validate_renewal_commands",
    "validate_renewal_owner",
    "validate_retained_harness_readmission_plan",
]
