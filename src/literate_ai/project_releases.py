"""Project-owned release policy, planning, preparation, and publication."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext, suppress
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from literate_ai.adapters._processes import run_with_tree_kill
from literate_ai.adapters.builders._process import run_bounded_process
from literate_ai.adapters.execution_dispatch import (
    ExecutionDispatchAdapterError,
    load_execution_worker_catalog,
)
from literate_ai.adapters.live_test_selection import (
    remote_live_gate_overlay,
    try_resolve_live_test_selection,
)
from literate_ai.adapters.release_readme import (
    ReadmeLatestReleasePolicy,
    ReleaseReadmeError,
    verify_remote_release_readme,
)
from literate_ai.adapters.release_worker_checkout import (
    BUSY_CHECKOUT,
    DIRTY_CHECKOUT,
    UNSAFE_CHECKOUT,
    ReleaseWorkerCheckout,
    release_worker_origin,
)
from literate_ai.adapters.remote_transport import (
    BoundedRemoteProcessRunner,
    RemoteWorkerTransport,
    remote_execute_arguments,
)
from literate_ai.adapters.ssh_transport import SshTransportError
from literate_ai.adapters.user_assets import (
    UserAssetPathError,
    resolve_worker_config_path,
)
from literate_ai.application.project_tracker import exact_git_revision
from literate_ai.contracts import (
    ExecutionWorker,
    ExecutionWorkerKind,
    SemanticVersion,
    canonical_identity,
)
from literate_ai.diagnostics import report_progress
from literate_ai.evidence_ledger import (
    EvidenceNode,
    EvidenceRun,
    attach_run,
    open_run,
    record_subprocess,
)
from literate_ai.perf import PerformanceRecorder
from literate_ai.projects import (
    PROJECT_FILENAME,
    ProjectConfigurationStore,
    ProjectError,
    configured_component_coordinate,
    discover_project,
)
from literate_ai.release_qualification import (
    QUALIFICATION_RECORD_SCHEMA,
    QualificationRunner,
    ReleaseQualificationError,
    ReleaseQualificationPolicy,
    coverage_cells,
    plan_qualification,
    require_qualification_record,
)

RELEASE_TARGETS = frozenset({"local", "github", "gitlab", "tiered"})
WORKERS_CATALOG_FILE = "workers.json"
_GITHUB_POLL_INTERVAL_SECONDS = 15

RELEASE_POLICY_FILE = "literate.release.json"
RELEASE_POLICY_SCHEMA = "literate-ai/release-policy@2"
LEGACY_RELEASE_POLICY_SCHEMA = "literate-ai/release-policy@1"
RELEASE_PLAN_SCHEMA = "literate-ai/release-plan@1"
PREPARED_RELEASE_SCHEMA = "literate-ai/prepared-release@2"
LEGACY_PREPARED_RELEASE_SCHEMA = "literate-ai/prepared-release@1"
PUBLICATION_RECEIPT_SCHEMA = "literate-ai/release-publication-receipt@1"
PUBLISHED_VERIFICATION_SCHEMA = "literate-ai/release-published-verification@1"
DOCUMENT_PAIR_PUBLICATION_SCHEMA = "literate-ai/release-document-pair-publication@1"
RELEASE_BACKPORT_SCHEMA = "literate-ai/release-backport@1"
RELEASE_BACKPORT_STATUS_SCHEMA = "literate-ai/release-backport-status@1"

_RELATIVE_PATH = re.compile(r"^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9._/-]+$")
_PYTHON_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
_QUOTED_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CARGO_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")
_REMOTE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_TAG_PREFIX = re.compile(r"[A-Za-z0-9._-]*")
_COLLATERAL_RESOURCE_ID = re.compile(r"[A-Za-z0-9_-]{10,256}")
_MAJOR_MINOR = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_RELEASE_LINE = re.compile(r"^release/(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.x$")
_RELEASE_ENGINEER = re.compile(r"^- `([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))`$")
_GOAL_ID = re.compile(r"^[A-Z][A-Z0-9-]*-[0-9]+$")


class ProjectReleaseError(RuntimeError):
    """A release phase could not preserve its declared authority boundary."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class VersionBinding:
    path: str
    format: str
    selectors: tuple[str, ...]

    @classmethod
    def from_dict(cls, value: object, *, path: str) -> VersionBinding:
        data = _mapping(value, path)
        _keys(data, path, {"path", "format", "selectors"})
        relative = _relative_path(data["path"], f"{path}.path")
        format_name = _string(data["format"], f"{path}.format")
        if format_name not in {
            "json-pointer",
            "python-constant",
            "quoted-constant",
            "cargo-lock-package",
        }:
            _fail(
                f"{path}.format",
                "must be json-pointer, python-constant, quoted-constant, "
                "or cargo-lock-package",
            )
        selectors = _strings(data["selectors"], f"{path}.selectors", minimum=1)
        if len(set(selectors)) != len(selectors):
            _fail(f"{path}.selectors", "selectors must be unique")
        if format_name == "json-pointer":
            if any(not item.startswith("/") or item == "/" for item in selectors):
                _fail(f"{path}.selectors", "JSON selectors must be non-root pointers")
        elif format_name == "cargo-lock-package":
            if any(not _CARGO_NAME.fullmatch(item) for item in selectors):
                _fail(f"{path}.selectors", "Cargo selectors must be package names")
        else:
            names = _QUOTED_NAME if format_name == "quoted-constant" else _PYTHON_NAME
            if any(not names.fullmatch(item) for item in selectors):
                _fail(f"{path}.selectors", "constant selectors must be names")
        return cls(relative, format_name, selectors)

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "format": self.format,
            "selectors": list(self.selectors),
        }


@dataclass(frozen=True, slots=True)
class ReleaseContributionsPolicy:
    current_milestone: str
    roadmap_goal_manifest: str | None = None

    @classmethod
    def from_dict(cls, value: object, *, path: str) -> ReleaseContributionsPolicy:
        data = _mapping(value, path)
        manifest_raw = data.pop("roadmap_goal_manifest", None)
        _keys(data, path, {"current_milestone"})
        milestone = _string(data["current_milestone"], f"{path}.current_milestone")
        remainder = milestone.replace("{version}", "")
        if milestone.count("{version}") > 1 or "{" in remainder or "}" in remainder:
            _fail(
                f"{path}.current_milestone",
                "must be a literal milestone or contain one {version} placeholder",
            )
        manifest = (
            None
            if manifest_raw is None
            else _relative_path(manifest_raw, f"{path}.roadmap_goal_manifest")
        )
        return cls(milestone, manifest)

    def to_dict(self) -> dict[str, str]:
        return {
            "current_milestone": self.current_milestone,
            **(
                {"roadmap_goal_manifest": self.roadmap_goal_manifest}
                if self.roadmap_goal_manifest is not None
                else {}
            ),
        }


@dataclass(frozen=True, slots=True)
class ScopeOverrideRecord:
    """Explicit directing-user scope override for a frozen release train (ADR 0085)."""

    goal_id: str
    approved_by: str
    approval_reference: str
    reason: str

    @classmethod
    def from_dict(cls, value: object, *, path: str) -> ScopeOverrideRecord:
        data = _mapping(value, path)
        _keys(data, path, {"id", "approved_by", "approval_reference", "reason"})
        goal_id = _string(data["id"], f"{path}.id")
        if _GOAL_ID.fullmatch(goal_id) is None:
            _fail(f"{path}.id", "must be a canonical roadmap goal ID")
        approved_by = _string(data["approved_by"], f"{path}.approved_by")
        if approved_by != "user":
            _fail(
                f"{path}.approved_by",
                "scope overrides require directing-user approval ('user')",
            )
        approval_reference = _string(
            data["approval_reference"], f"{path}.approval_reference"
        )
        reason = _string(data["reason"], f"{path}.reason")
        return cls(goal_id, approved_by, approval_reference, reason)

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.goal_id,
            "approved_by": self.approved_by,
            "approval_reference": self.approval_reference,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class ReleaseScopeFreezePolicy:
    """Scope-freeze baseline and approved override records per release train."""

    frozen_releases: dict[str, tuple[str, ...]]
    approved_overrides: dict[str, tuple[ScopeOverrideRecord, ...]]
    enforce_on_existing_release_line: bool = True
    default_next_milestone: str | None = None

    @classmethod
    def from_dict(cls, value: object, *, path: str) -> ReleaseScopeFreezePolicy:
        data = _mapping(value, path)
        allowed_keys = {
            "frozen_releases",
            "approved_overrides",
            "enforce_on_existing_release_line",
            "default_next_milestone",
        }
        unknown = sorted(set(data) - allowed_keys)
        if unknown:
            _fail(path, f"unexpected fields: {', '.join(unknown)}")
        frozen_raw = data.get("frozen_releases", {})
        frozen_map = _mapping(frozen_raw, f"{path}.frozen_releases")
        frozen_releases: dict[str, tuple[str, ...]] = {}
        for release_key, goals_raw in sorted(frozen_map.items()):
            goals = _strings(
                goals_raw, f"{path}.frozen_releases.{release_key}", minimum=0
            )
            if len(set(goals)) != len(goals) or any(
                _GOAL_ID.fullmatch(g) is None for g in goals
            ):
                _fail(
                    f"{path}.frozen_releases.{release_key}",
                    "must contain unique canonical roadmap goal IDs",
                )
            frozen_releases[release_key] = goals
        overrides_raw = data.get("approved_overrides", {})
        overrides_map = _mapping(overrides_raw, f"{path}.approved_overrides")
        approved_overrides: dict[str, tuple[ScopeOverrideRecord, ...]] = {}
        for release_key, entries_raw in sorted(overrides_map.items()):
            if not isinstance(entries_raw, list):
                _fail(
                    f"{path}.approved_overrides.{release_key}",
                    "must be an array of scope override records",
                )
            parsed_overrides = tuple(
                ScopeOverrideRecord.from_dict(
                    item, path=f"{path}.approved_overrides.{release_key}[{idx}]"
                )
                for idx, item in enumerate(entries_raw)
            )
            override_ids = [item.goal_id for item in parsed_overrides]
            if len(set(override_ids)) != len(override_ids):
                _fail(
                    f"{path}.approved_overrides.{release_key}",
                    "override goal IDs must be unique",
                )
            approved_overrides[release_key] = parsed_overrides
        enforce = data.get("enforce_on_existing_release_line", True)
        if not isinstance(enforce, bool):
            _fail(f"{path}.enforce_on_existing_release_line", "must be boolean")
        default_next_raw = data.get("default_next_milestone")
        default_next = (
            None
            if default_next_raw is None
            else _string(default_next_raw, f"{path}.default_next_milestone")
        )
        return cls(
            frozen_releases=frozen_releases,
            approved_overrides=approved_overrides,
            enforce_on_existing_release_line=enforce,
            default_next_milestone=default_next,
        )

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "frozen_releases": {
                k: list(v) for k, v in sorted(self.frozen_releases.items())
            },
            "approved_overrides": {
                k: [item.to_dict() for item in v]
                for k, v in sorted(self.approved_overrides.items())
            },
            "enforce_on_existing_release_line": self.enforce_on_existing_release_line,
        }
        if self.default_next_milestone is not None:
            result["default_next_milestone"] = self.default_next_milestone
        return result


@dataclass(frozen=True, slots=True)
class ReleaseTrainPolicy:
    """Bounded release-train policy (ADR 0085): WIP caps, freeze, parallel lines."""

    max_blocking_goals: int | None = None
    applies_to_releases_at_or_after: str | None = None
    scope_freeze: ReleaseScopeFreezePolicy | None = None
    collateral_opt_in_releases: tuple[str, ...] = ()
    parallel_release_lines: bool = True
    roadmap_goal_manifest: str | None = None

    @classmethod
    def from_dict(cls, value: object, *, path: str) -> ReleaseTrainPolicy:
        data = _mapping(value, path)
        allowed_keys = {
            "max_blocking_goals",
            "applies_to_releases_at_or_after",
            "scope_freeze",
            "collateral_opt_in_releases",
            "parallel_release_lines",
            "roadmap_goal_manifest",
        }
        unknown = sorted(set(data) - allowed_keys)
        if unknown:
            _fail(path, f"unexpected fields: {', '.join(unknown)}")
        max_blocking = data.get("max_blocking_goals")
        if max_blocking is not None and (
            type(max_blocking) is not int or not 1 <= max_blocking <= 1000
        ):
            _fail(
                f"{path}.max_blocking_goals",
                "must be an integer between 1 and 1000",
            )
        applies_floor_raw = data.get("applies_to_releases_at_or_after")
        applies_floor = (
            None
            if applies_floor_raw is None
            else _string(applies_floor_raw, f"{path}.applies_to_releases_at_or_after")
        )
        scope_freeze_raw = data.get("scope_freeze")
        scope_freeze = (
            None
            if scope_freeze_raw is None
            else ReleaseScopeFreezePolicy.from_dict(
                scope_freeze_raw, path=f"{path}.scope_freeze"
            )
        )
        opt_in_raw = data.get("collateral_opt_in_releases", ())
        opt_in = (
            ()
            if opt_in_raw == ()
            else _strings(opt_in_raw, f"{path}.collateral_opt_in_releases", minimum=0)
        )
        if len(set(opt_in)) != len(opt_in):
            _fail(
                f"{path}.collateral_opt_in_releases",
                "opt-in release versions must be unique",
            )
        parallel = data.get("parallel_release_lines", True)
        if not isinstance(parallel, bool):
            _fail(f"{path}.parallel_release_lines", "must be boolean")
        manifest_raw = data.get("roadmap_goal_manifest")
        manifest = (
            None
            if manifest_raw is None
            else _relative_path(manifest_raw, f"{path}.roadmap_goal_manifest")
        )
        return cls(
            max_blocking_goals=max_blocking,
            applies_to_releases_at_or_after=applies_floor,
            scope_freeze=scope_freeze,
            collateral_opt_in_releases=opt_in,
            parallel_release_lines=parallel,
            roadmap_goal_manifest=manifest,
        )

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "parallel_release_lines": self.parallel_release_lines,
        }
        if self.max_blocking_goals is not None:
            result["max_blocking_goals"] = self.max_blocking_goals
        if self.applies_to_releases_at_or_after is not None:
            result["applies_to_releases_at_or_after"] = (
                self.applies_to_releases_at_or_after
            )
        if self.scope_freeze is not None:
            result["scope_freeze"] = self.scope_freeze.to_dict()
        if self.collateral_opt_in_releases:
            result["collateral_opt_in_releases"] = list(self.collateral_opt_in_releases)
        if self.roadmap_goal_manifest is not None:
            result["roadmap_goal_manifest"] = self.roadmap_goal_manifest
        return result


@dataclass(frozen=True, slots=True)
class ReleaseCollateralPolicy:
    name: str
    ecosystem: str
    required_for: tuple[str, ...]
    presentation_path: str
    narrative_path: str
    verification_report_path: str
    publication_receipt_path: str
    presentation_resource_id: str
    narrative_resource_id: str
    opt_in_releases: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, value: object, *, path: str) -> ReleaseCollateralPolicy:
        data = _mapping(value, path)
        opt_in_raw = data.pop("opt_in_releases", None)
        _keys(
            data,
            path,
            {
                "kind",
                "name",
                "ecosystem",
                "required_for",
                "artifacts",
                "verification_report",
                "publication_receipt",
                "resources",
            },
        )
        if data["kind"] != "document-pair":
            _fail(f"{path}.kind", "only document-pair is currently supported")
        required_for = _strings(data["required_for"], f"{path}.required_for")
        allowed_classes = {"initial", "minor", "major"}
        if (
            len(set(required_for)) != len(required_for)
            or not set(required_for) <= allowed_classes
        ):
            _fail(
                f"{path}.required_for",
                "must contain unique initial, minor, or major release classes",
            )
        opt_in_releases: tuple[str, ...] = ()
        if opt_in_raw is not None:
            opt_in_releases = _strings(opt_in_raw, f"{path}.opt_in_releases", minimum=0)
            if len(set(opt_in_releases)) != len(opt_in_releases):
                _fail(
                    f"{path}.opt_in_releases",
                    "opt-in release versions must be unique",
                )
        artifacts = _mapping(data["artifacts"], f"{path}.artifacts")
        _keys(artifacts, f"{path}.artifacts", {"presentation", "narrative"})
        resources = _mapping(data["resources"], f"{path}.resources")
        _keys(resources, f"{path}.resources", {"presentation", "narrative"})
        resource_ids = tuple(
            _string(resources[member], f"{path}.resources.{member}")
            for member in ("presentation", "narrative")
        )
        if any(
            _COLLATERAL_RESOURCE_ID.fullmatch(resource_id) is None
            for resource_id in resource_ids
        ):
            _fail(f"{path}.resources", "resource IDs must be opaque safe identifiers")
        return cls(
            _string(data["name"], f"{path}.name"),
            _string(data["ecosystem"], f"{path}.ecosystem"),
            required_for,
            _relative_path(artifacts["presentation"], f"{path}.artifacts.presentation"),
            _relative_path(artifacts["narrative"], f"{path}.artifacts.narrative"),
            _relative_path(data["verification_report"], f"{path}.verification_report"),
            _relative_path(data["publication_receipt"], f"{path}.publication_receipt"),
            resource_ids[0],
            resource_ids[1],
            opt_in_releases,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": "document-pair",
            "name": self.name,
            "ecosystem": self.ecosystem,
            "required_for": list(self.required_for),
            **(
                {"opt_in_releases": list(self.opt_in_releases)}
                if self.opt_in_releases
                else {}
            ),
            "artifacts": {
                "presentation": self.presentation_path,
                "narrative": self.narrative_path,
            },
            "verification_report": self.verification_report_path,
            "publication_receipt": self.publication_receipt_path,
            "resources": {
                "presentation": self.presentation_resource_id,
                "narrative": self.narrative_resource_id,
            },
        }


@dataclass(frozen=True, slots=True)
class ReleasePolicy:
    schema: str
    version_scheme: str
    version_authority: VersionBinding
    version_mirrors: tuple[VersionBinding, ...]
    allowed_transitions: tuple[str, ...]
    gate_argv: tuple[str, ...]
    gate_timeout_seconds: int
    changelog_path: str
    unreleased_heading: str
    tag_prefix: str
    signed_tag: bool
    remote: str
    provider_kind: str | None
    provider_repository: str | None
    documentation_authority_paths: tuple[str, ...]
    default_branch: str | None
    contributions: ReleaseContributionsPolicy | None
    collateral: tuple[ReleaseCollateralPolicy, ...]
    artifact_gate: dict[str, Any] | None = None
    authenticated_receipt: dict[str, Any] | None = None
    qualification: ReleaseQualificationPolicy | None = None
    readme_latest_release: ReadmeLatestReleasePolicy | None = None
    release_train: ReleaseTrainPolicy | None = None

    @classmethod
    def from_dict(cls, value: object) -> ReleasePolicy:
        data = _mapping(value, "release_policy")
        # Optional: absent in existing/downstream policies, which stay valid
        # unchanged. Present here so litai release prepare can atomically
        # refresh a stale documentation-authority marker in the same
        # declared-scope commit as the version bump (see #55).
        documentation_authority_raw = data.pop("documentation_authority", None)
        # Optional: absent in existing/downstream policies, which stay valid
        # unchanged (feature is opt-in). When present, publish_release()
        # automatically advances this branch's version past whichever
        # release it just published, whenever that release landed on a
        # different branch -- see advance_default_branch_version()'s
        # docstring for why this matters.
        default_branch_raw = data.pop("default_branch", None)
        contributions_raw = data.pop("contributions", None)
        collateral_raw = data.pop("collateral", None)
        artifact_gate = data.pop("artifact_gate", None)
        authenticated_receipt = data.pop("authenticated_receipt", None)
        # Optional: the platforms and actions a release must cover, and when CI
        # is required to cover them (see literate_ai.release_qualification).
        qualification_raw = data.pop("qualification", None)
        readme_raw = data.pop("readme_latest_release", None)
        release_train_raw = data.pop("release_train", None)
        if authenticated_receipt is not None:
            from literate_ai.adapters.release_evidence import (
                validate_release_evidence_policy,
            )

            try:
                authenticated_receipt = validate_release_evidence_policy(
                    authenticated_receipt
                )
            except (ValueError, TypeError) as exc:
                _fail("release_policy.authenticated_receipt", str(exc))
        if artifact_gate is not None:
            artifact_gate = _mapping(artifact_gate, "release_policy.artifact_gate")
            _keys(
                artifact_gate,
                "release_policy.artifact_gate",
                {
                    "argv",
                    "timeout_seconds",
                    "manifest",
                    "required_roles",
                },
            )
            _strings(artifact_gate["argv"], "artifact_gate.argv", minimum=1)
            roles = _strings(
                artifact_gate["required_roles"],
                "artifact_gate.required_roles",
                minimum=1,
            )
            if len(set(roles)) != len(roles):
                _fail("artifact_gate.required_roles", "roles must be unique")
            _relative_path(artifact_gate["manifest"], "artifact_gate.manifest")
            timeout = artifact_gate["timeout_seconds"]
            if type(timeout) is not int or not 1 <= timeout <= 604800:
                _fail(
                    "artifact_gate.timeout_seconds",
                    "must be an integer from 1 to 604800",
                )
        _keys(
            data,
            "release_policy",
            {
                "schema",
                "version_scheme",
                "version_authority",
                "version_mirrors",
                "allowed_transitions",
                "gate",
                "changelog",
                "tag",
                "remote",
                "provider",
            },
        )
        schema = data["schema"]
        if schema not in {RELEASE_POLICY_SCHEMA, LEGACY_RELEASE_POLICY_SCHEMA}:
            _fail(
                "release_policy.schema",
                f"must be {RELEASE_POLICY_SCHEMA} or {LEGACY_RELEASE_POLICY_SCHEMA}",
            )
        version_scheme = _string(
            data["version_scheme"], "release_policy.version_scheme"
        )
        if version_scheme not in {"semver", "pep440"}:
            _fail("release_policy.version_scheme", "must be semver or pep440")
        authority = VersionBinding.from_dict(
            data["version_authority"], path="release_policy.version_authority"
        )
        mirrors_raw = data["version_mirrors"]
        if not isinstance(mirrors_raw, list):
            _fail("release_policy.version_mirrors", "must be an array")
        mirrors = tuple(
            VersionBinding.from_dict(
                item, path=f"release_policy.version_mirrors[{index}]"
            )
            for index, item in enumerate(mirrors_raw)
        )
        bindings = (authority, *mirrors)
        paths = tuple(item.path for item in bindings)
        if len(set(paths)) != len(paths):
            _fail("release_policy.version_mirrors", "binding paths must be unique")
        transitions = _strings(
            data["allowed_transitions"],
            "release_policy.allowed_transitions",
            minimum=1,
        )
        allowed = {"patch", "minor", "major", "prerelease", "explicit"}
        if len(set(transitions)) != len(transitions) or not set(transitions) <= allowed:
            _fail(
                "release_policy.allowed_transitions",
                "must contain unique supported transitions",
            )
        gate = _mapping(data["gate"], "release_policy.gate")
        _keys(gate, "release_policy.gate", {"argv", "timeout_seconds"})
        gate_argv = _strings(gate["argv"], "release_policy.gate.argv", minimum=1)
        timeout = gate["timeout_seconds"]
        if (
            not isinstance(timeout, int)
            or isinstance(timeout, bool)
            or not 1 <= timeout <= 604800
        ):
            _fail(
                "release_policy.gate.timeout_seconds",
                "must be an integer from 1 to 604800",
            )
        changelog = _mapping(data["changelog"], "release_policy.changelog")
        _keys(changelog, "release_policy.changelog", {"path", "unreleased_heading"})
        changelog_path = _relative_path(
            changelog["path"], "release_policy.changelog.path"
        )
        if changelog_path in paths:
            _fail(
                "release_policy.changelog.path",
                "must be distinct from every version binding path",
            )
        heading = _string(
            changelog["unreleased_heading"],
            "release_policy.changelog.unreleased_heading",
        )
        if not heading.startswith("## "):
            _fail(
                "release_policy.changelog.unreleased_heading",
                "must be a level-two Markdown heading",
            )
        tag = _mapping(data["tag"], "release_policy.tag")
        _keys(tag, "release_policy.tag", {"prefix", "signed"})
        prefix = _string(tag["prefix"], "release_policy.tag.prefix", allow_empty=True)
        if not _TAG_PREFIX.fullmatch(prefix):
            _fail("release_policy.tag.prefix", "contains unsupported characters")
        signed = tag["signed"]
        if not isinstance(signed, bool):
            _fail("release_policy.tag.signed", "must be boolean")
        remote = _string(data["remote"], "release_policy.remote")
        if not _REMOTE.fullmatch(remote):
            _fail("release_policy.remote", "must be a portable Git remote name")
        provider = data["provider"]
        provider_kind: str | None = None
        provider_repository: str | None = None
        if provider is not None:
            provider_data = _mapping(provider, "release_policy.provider")
            _keys(provider_data, "release_policy.provider", {"kind", "repository"})
            provider_kind = _string(
                provider_data["kind"], "release_policy.provider.kind"
            )
            if provider_kind != "github":
                _fail(
                    "release_policy.provider.kind", "only github is currently supported"
                )
            provider_repository = _string(
                provider_data["repository"], "release_policy.provider.repository"
            )
            if not _REPOSITORY.fullmatch(provider_repository):
                _fail(
                    "release_policy.provider.repository",
                    "must be an owner/repository name",
                )
        documentation_authority_paths: tuple[str, ...] = ()
        if documentation_authority_raw is not None:
            documentation_authority_paths = tuple(
                _relative_path(item, f"release_policy.documentation_authority[{index}]")
                for index, item in enumerate(
                    _strings(
                        documentation_authority_raw,
                        "release_policy.documentation_authority",
                    )
                )
            )
            if len(set(documentation_authority_paths)) != len(
                documentation_authority_paths
            ):
                _fail(
                    "release_policy.documentation_authority",
                    "paths must be unique",
                )
        default_branch: str | None = None
        if default_branch_raw is not None:
            default_branch = _string(
                default_branch_raw, "release_policy.default_branch"
            )
            if not _BRANCH_NAME.fullmatch(default_branch):
                _fail(
                    "release_policy.default_branch",
                    "branch name is not a safe identifier",
                )
        contributions = (
            None
            if contributions_raw is None
            else ReleaseContributionsPolicy.from_dict(
                contributions_raw, path="release_policy.contributions"
            )
        )
        collateral: tuple[ReleaseCollateralPolicy, ...] = ()
        if collateral_raw is not None:
            if not isinstance(collateral_raw, list):
                _fail("release_policy.collateral", "must be an array")
            collateral = tuple(
                ReleaseCollateralPolicy.from_dict(
                    item, path=f"release_policy.collateral[{index}]"
                )
                for index, item in enumerate(collateral_raw)
            )
            names = tuple(item.name for item in collateral)
            if len(names) != len(set(names)):
                _fail("release_policy.collateral", "deliverable names must be unique")
        qualification = None
        if qualification_raw is not None:
            try:
                qualification = ReleaseQualificationPolicy.from_dict(
                    qualification_raw, gate_argv=gate_argv
                )
            except ReleaseQualificationError as exc:
                _fail("release_policy.qualification", str(exc))
        readme = None
        if readme_raw is not None:
            if schema != RELEASE_POLICY_SCHEMA or provider_kind != "github":
                _fail(
                    "release_policy.readme_latest_release",
                    "requires policy @2 and GitHub",
                )
            try:
                readme = ReadmeLatestReleasePolicy.from_dict(readme_raw)
            except (ValueError, TypeError) as exc:
                _fail("release_policy.readme_latest_release", str(exc))
        release_train = None
        if release_train_raw is not None:
            if schema != RELEASE_POLICY_SCHEMA:
                _fail(
                    "release_policy.release_train",
                    "requires policy @2",
                )
            release_train = ReleaseTrainPolicy.from_dict(
                release_train_raw, path="release_policy.release_train"
            )
        return cls(
            schema,
            version_scheme,
            authority,
            mirrors,
            transitions,
            gate_argv,
            timeout,
            changelog_path,
            heading,
            prefix,
            signed,
            remote,
            provider_kind,
            provider_repository,
            documentation_authority_paths,
            default_branch,
            contributions,
            collateral,
            artifact_gate,
            authenticated_receipt,
            qualification,
            readme,
            release_train,
        )

    @property
    def identity(self) -> str:
        return canonical_identity(self.to_dict()).uri

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "version_scheme": self.version_scheme,
            "version_authority": self.version_authority.to_dict(),
            "version_mirrors": [item.to_dict() for item in self.version_mirrors],
            "allowed_transitions": list(self.allowed_transitions),
            "gate": {
                "argv": list(self.gate_argv),
                "timeout_seconds": self.gate_timeout_seconds,
            },
            "changelog": {
                "path": self.changelog_path,
                "unreleased_heading": self.unreleased_heading,
            },
            "tag": {"prefix": self.tag_prefix, "signed": self.signed_tag},
            "remote": self.remote,
            "provider": (
                None
                if self.provider_kind is None
                else {
                    "kind": self.provider_kind,
                    "repository": self.provider_repository,
                }
            ),
            "documentation_authority": list(self.documentation_authority_paths),
            **(
                {"artifact_gate": self.artifact_gate}
                if self.artifact_gate is not None
                else {}
            ),
            **(
                {"readme_latest_release": self.readme_latest_release.to_dict()}
                if self.readme_latest_release is not None
                else {}
            ),
            **(
                {"qualification": self.qualification.to_dict()}
                if self.qualification is not None
                else {}
            ),
            **(
                {"authenticated_receipt": self.authenticated_receipt}
                if self.authenticated_receipt is not None
                else {}
            ),
            **(
                {"default_branch": self.default_branch}
                if self.default_branch is not None
                else {}
            ),
            **(
                {"contributions": self.contributions.to_dict()}
                if self.contributions is not None
                else {}
            ),
            **(
                {"collateral": [item.to_dict() for item in self.collateral]}
                if self.collateral
                else {}
            ),
            **(
                {"release_train": self.release_train.to_dict()}
                if self.release_train is not None
                else {}
            ),
        }


def _fail(path: str, message: str) -> None:
    raise ProjectReleaseError("release.policy_invalid", f"{path}: {message}")


def _mapping(value: object, path: str) -> dict[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        _fail(path, "must be an object")
    return dict(value)


def _keys(data: dict[str, Any], path: str, expected: set[str]) -> None:
    missing = expected - data.keys()
    extra = data.keys() - expected
    if missing or extra:
        details = []
        if missing:
            details.append("missing " + ", ".join(sorted(missing)))
        if extra:
            details.append("unknown " + ", ".join(sorted(extra)))
        _fail(path, "; ".join(details))


def _string(value: object, path: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value):
        _fail(path, "must be a string" if allow_empty else "must be a non-empty string")
    if len(value.encode("utf-8")) > 4096 or "\x00" in value:
        _fail(path, "is too large or contains NUL")
    return value


def _strings(value: object, path: str, *, minimum: int = 0) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) < minimum or len(value) > 128:
        _fail(path, f"must be an array with {minimum}..128 entries")
    result = tuple(
        _string(item, f"{path}[{index}]") for index, item in enumerate(value)
    )
    return result


def _relative_path(value: object, path: str) -> str:
    raw = _string(value, path)
    if not _RELATIVE_PATH.fullmatch(raw) or "//" in raw:
        _fail(path, "must be a safe project-relative portable path")
    return raw


def _project_root(selected: Path) -> Path:
    try:
        project = discover_project(selected.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise ProjectReleaseError(
            "release.project_unavailable", "cannot resolve the selected project"
        ) from exc
    if project is None:
        raise ProjectReleaseError(
            "release.project_not_found", "no literate.project.json found"
        )
    if project.definition.framework_directory is not None:
        from literate_ai.adapters.conversion_authority import (
            ConversionAuthorityError,
            FilesystemConversionAuthorityStore,
        )
        from literate_ai.adapters.project_initialization import (
            INITIALIZATION_BASELINE_FILE,
        )
        from literate_ai.adapters.project_updates import (
            ProjectUpdateError,
            _read_contract,
        )
        from literate_ai.contracts import ProjectInitializationBaseline

        try:
            baseline = _read_contract(
                project.root,
                INITIALIZATION_BASELINE_FILE,
                ProjectInitializationBaseline,
            )
            conversion = FilesystemConversionAuthorityStore(
                project.root
            ).load_optional()
        except (ConversionAuthorityError, ProjectUpdateError, ProjectError) as exc:
            raise ProjectReleaseError(
                "release.contained_profile_unavailable",
                "contained release requires initialization and conversion authority",
            ) from exc
        if baseline.profile != "generated" or (
            conversion is not None
            and conversion.project_id != project.definition.project_id
        ):
            raise ProjectReleaseError(
                "release.native_profile_unsupported",
                "The contained native profile keeps release execution with "
                "native tooling",
            )
        selected_policy = _release_policy_path(project.root)
        if selected_policy.is_symlink() or not selected_policy.is_file():
            raise ProjectReleaseError(
                "release.policy_unavailable", "contained release policy is unavailable"
            )
    return project.root


def _read_json(path: Path, *, code: str) -> object:
    try:
        if path.is_symlink() or not path.is_file():
            raise OSError
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProjectReleaseError(code, f"cannot read canonical JSON: {path}") from exc


def _release_policy_path(root: Path) -> Path:
    """Select the release-policy input at the declared framework coordinate."""
    context = ProjectConfigurationStore.context(root)
    selected = context.framework_path(RELEASE_POLICY_FILE)
    legacy = root / RELEASE_POLICY_FILE
    if selected != legacy and os.path.lexists(legacy):
        raise ProjectReleaseError(
            "release.policy_ambiguous",
            "application-root release policy shadows the declared contained policy",
        )
    return selected


def load_release_policy(project: Path) -> tuple[Path, ReleasePolicy]:
    root = _project_root(project)
    policy_path = _release_policy_path(root)
    policy = parse_configured_release_policy(
        _read_json(policy_path, code="release.policy_unavailable"),
        _repository_policy(root),
    )
    return root, policy


def parse_configured_release_policy(
    document: object, repository_policy: object | None
) -> ReleasePolicy:
    """Validate release-policy data and reconcile its repository default branch."""
    policy = ReleasePolicy.from_dict(document)
    repository_branch = getattr(repository_policy, "default_branch", None)
    if isinstance(repository_branch, str):
        if (
            policy.default_branch is not None
            and policy.default_branch != repository_branch
        ):
            raise ProjectReleaseError(
                "release.policy_conflict",
                "release policy default_branch differs from repository policy",
            )
        policy = replace(policy, default_branch=repository_branch)
    return policy


def _require_semver_release(policy: ReleasePolicy) -> None:
    """Historical policies remain readable but cannot select release semantics."""
    if policy.version_scheme != "semver":
        raise ProjectReleaseError(
            "release.semver_required",
            "release operations require version_scheme 'semver'; migrate the "
            "policy and declared version bindings before releasing",
        )


def _release_engineers(root: Path) -> tuple[str, ...]:
    repository_policy = _repository_policy(root)
    source = getattr(
        repository_policy, "release_engineer_source", "README.md#release-engineers"
    )
    path_text, separator, fragment = source.partition("#")
    if not separator or not fragment:
        raise ProjectReleaseError(
            "release.engineers_unavailable", "release engineer source is invalid"
        )
    document = root.joinpath(*Path(path_text).parts)
    try:
        text = document.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ProjectReleaseError(
            "release.engineers_unavailable", "release engineer source is unavailable"
        ) from exc
    lines = text.splitlines()
    headings = [
        (index, len(match.group(1)), match.group(2))
        for index, line in enumerate(lines)
        if (match := re.fullmatch(r"(#{1,6})\s+(.+?)\s*", line))
    ]
    selected = next(
        (
            item
            for item in headings
            if re.sub(r"[^a-z0-9 -]", "", item[2].casefold()).replace(" ", "-")
            == fragment.casefold()
        ),
        None,
    )
    if selected is None:
        raise ProjectReleaseError(
            "release.engineers_unavailable",
            f"release engineer section #{fragment} is unavailable",
        )
    start, level, _heading = selected
    engineers: list[str] = []
    for line in lines[start + 1 :]:
        heading = re.match(r"^(#{1,6})\s", line)
        if heading and len(heading.group(1)) <= level:
            break
        match = _RELEASE_ENGINEER.fullmatch(line)
        if match:
            engineers.append(match.group(1))
    if not engineers:
        raise ProjectReleaseError(
            "release.engineers_unavailable",
            "release engineer section must contain exact `- `github-login`` bullets",
        )
    return tuple(engineers)


def _resolve_actor(root: Path, policy: ReleasePolicy, actor: str | None) -> str:
    if policy.provider_kind != "github":
        if actor is not None and _RELEASE_ENGINEER.fullmatch(f"- `{actor}`"):
            return actor
        raise ProjectReleaseError(
            "release.actor_unavailable",
            "non-GitHub release operations require an explicit actor",
        )
    try:
        completed = subprocess.run(
            ("gh", "api", "user", "--jq", ".login"),
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProjectReleaseError(
            "release.actor_unavailable", "cannot resolve the authenticated GitHub actor"
        ) from exc
    login = completed.stdout.strip()
    if completed.returncode or not _RELEASE_ENGINEER.fullmatch(f"- `{login}`"):
        raise ProjectReleaseError(
            "release.actor_unavailable", "cannot resolve the authenticated GitHub actor"
        )
    if actor is not None and actor != login:
        raise ProjectReleaseError(
            "release.actor_mismatch",
            f"asserted actor {actor!r} does not match authenticated GitHub actor",
        )
    return login


def _repository_policy(root: Path) -> object | None:
    try:
        project = discover_project(root)
    except (OSError, ValueError):
        return None
    definition = getattr(project, "definition", None)
    return getattr(definition, "repository_policy", None)


def _repository_state(root: Path) -> tuple[object, str, str | None, str]:
    policy = _repository_policy(root)
    if policy is None:
        raise ProjectReleaseError(
            "release.repository_policy_unavailable",
            "project repository policy is unavailable",
        )
    state = getattr(getattr(policy, "main_state", None), "value", None)
    target = getattr(policy, "pre_release_version", None)
    branch = getattr(policy, "default_branch", None)
    if state not in {"free", "pre-release"} or not isinstance(branch, str):
        raise ProjectReleaseError(
            "release.repository_policy_unavailable",
            "project repository policy release state is unavailable",
        )
    return policy, state, target, branch


def _authorization_mode(root: Path) -> str:
    repository_policy = _repository_policy(root)
    mode = getattr(repository_policy, "patch_authority", None)
    if mode is None:
        mode = getattr(repository_policy, "release_mode", None)
    if mode is None:
        mode = getattr(repository_policy, "mode", None)
    value = getattr(mode, "value", mode)
    return value if value in {"strict", "loose"} else "strict"


def _repository_writers(root: Path) -> tuple[str, ...]:
    repository_policy = _repository_policy(root)
    writers = getattr(repository_policy, "writers", None)
    if writers is None:
        writers = getattr(repository_policy, "write_identities", ())
    if not isinstance(writers, (tuple, list, frozenset)):
        return ()
    return tuple(item for item in writers if isinstance(item, str))


def _authorize(
    root: Path,
    policy: ReleasePolicy,
    *,
    actor: str | None,
    operation: str,
    allow_break_glass: bool = False,
    break_glass_reason: str | None = None,
) -> dict[str, str | None]:
    resolved = _resolve_actor(root, policy, actor)
    engineers = _release_engineers(root)
    mode = _authorization_mode(root)
    if resolved in engineers:
        return {"actor": resolved, "mode": mode, "reason": None}
    if (
        allow_break_glass
        and mode == "loose"
        and resolved in _repository_writers(root)
        and isinstance(break_glass_reason, str)
        and break_glass_reason.strip()
    ):
        return {
            "actor": resolved,
            "mode": "break-glass",
            "reason": break_glass_reason.strip(),
        }
    raise ProjectReleaseError(
        "release.actor_unauthorized",
        f"{operation} requires a release engineer"
        + (
            " or an authorized loose-mode break-glass writer with a reason"
            if allow_break_glass
            else ""
        ),
    )


def _version_major_minor(version: str, scheme: str) -> str:
    canonical = _canonical_version(version, scheme)
    if scheme == "semver":
        parsed = SemanticVersion.parse(canonical)
        return f"{parsed.major}.{parsed.minor}"
    release = (*Version(canonical).release, 0, 0)
    return f"{release[0]}.{release[1]}"


def _require_pre_release_target(
    root: Path, policy: ReleasePolicy, version: str
) -> None:
    _repository, state, configured_target, _branch = _repository_state(root)
    target = _version_major_minor(version, policy.version_scheme)
    if state != "pre-release" or configured_target != target:
        raise ProjectReleaseError(
            "release.state_mismatch",
            f"release {target} requires main_state pre-release targeting {target}",
        )


def release_state(project: Path) -> dict[str, object]:
    root, policy = load_release_policy(project)
    _repository, state, target, default_branch = _repository_state(root)
    snapshot = _git_snapshot(root)
    return {
        "schema": "literate-ai/release-state@1",
        "main_state": state,
        "pre_release_version": target,
        "default_branch": default_branch,
        "branch": snapshot["branch"],
        "writable": True,
        "lockdown": {
            "active": state == "pre-release",
            "release_line": (f"release/{target}.x" if target is not None else None),
            "authorization_mode": _authorization_mode(root),
        },
    }


def set_release_state(
    project: Path,
    *,
    mode: str,
    pre_release_version: str | None,
    actor: str | None,
) -> dict[str, object]:
    root, policy = load_release_policy(project)
    authorization = _authorize(
        root, policy, actor=actor, operation="release state mutation"
    )
    if mode not in {"free", "pre-release"}:
        raise ProjectReleaseError(
            "release.state_invalid", "mode must be free or pre-release"
        )
    if mode == "free":
        if pre_release_version is not None:
            raise ProjectReleaseError(
                "release.state_invalid", "free state requires a null target"
            )
    elif pre_release_version is None or not _MAJOR_MINOR.fullmatch(pre_release_version):
        raise ProjectReleaseError(
            "release.state_invalid", "pre-release state requires major.minor target"
        )
    store = ProjectConfigurationStore(root)
    try:
        snapshot = store.read()
        repository_policy = snapshot.definition.repository_policy
        state_type = type(repository_policy.main_state)
        updated_policy = replace(
            repository_policy,
            main_state=state_type(mode),
            pre_release_version=pre_release_version,
        )
        store.update(
            snapshot,
            replace(snapshot.definition, repository_policy=updated_policy),
        )
    except (ProjectError, TypeError, ValueError) as exc:
        raise ProjectReleaseError(
            "release.state_update_failed", "repository policy state update failed"
        ) from exc
    return {**release_state(root), "authorization": authorization}


def _binding_path(root: Path, relative: str) -> Path:
    candidate = (
        ProjectConfigurationStore.context(root).manifest_path
        if relative == PROJECT_FILENAME
        else root.joinpath(*Path(relative).parts)
    )
    try:
        resolved_parent = candidate.parent.resolve(strict=True)
        resolved_root = root.resolve(strict=True)
    except OSError as exc:
        raise ProjectReleaseError(
            "release.binding_unavailable", f"binding parent is unavailable: {relative}"
        ) from exc
    if (
        resolved_parent != resolved_root
        and resolved_root not in resolved_parent.parents
    ):
        raise ProjectReleaseError(
            "release.binding_unsafe", f"binding escapes project: {relative}"
        )
    if candidate.is_symlink() or not candidate.is_file():
        raise ProjectReleaseError(
            "release.binding_unavailable", f"binding is not a regular file: {relative}"
        )
    return candidate


def _version_binding_paths(root: Path, policy: ReleasePolicy) -> tuple[str, ...]:
    return tuple(
        _binding_path(root, item.path).relative_to(root).as_posix()
        for item in (policy.version_authority, *policy.version_mirrors)
    )


def _release_placement_identity(root: Path, policy: ReleasePolicy) -> str | None:
    policy_path = _release_policy_path(root)
    if policy_path.parent == root:
        return None
    project = discover_project(root)
    assert project is not None
    gate_component = None
    if policy.gate_argv[:2] == ("litai", "test") and len(policy.gate_argv) > 2:
        declared = Path(policy.gate_argv[2]).as_posix()
        framework = policy_path.parent.relative_to(root).as_posix()
        if declared.startswith(
            (
                "components/",
                "samples/",
                f"{framework}/components/",
                f"{framework}/samples/",
            )
        ):
            try:
                gate_component = configured_component_coordinate(project, declared)
            except ProjectError as exc:
                raise ProjectReleaseError(exc.code, exc.message) from exc
            manifest = Path(gate_component)
            if manifest.name != "component.md":
                manifest /= "component.md"
            selected = _binding_path(root, manifest.as_posix())
            if selected.resolve(strict=True) != root / manifest:
                raise ProjectReleaseError(
                    "release.binding_unsafe", "release gate Component is redirected"
                )
    return canonical_identity(
        {
            "policy": policy_path.relative_to(root).as_posix(),
            "version_bindings": _version_binding_paths(root, policy),
            "gate_component": gate_component,
        }
    ).uri


def _require_release_placement(root: Path, policy: ReleasePolicy, record: dict) -> None:
    if record.get("authority_placement_identity") != _release_placement_identity(
        root, policy
    ):
        raise ProjectReleaseError(
            "release.plan_stale", "release authority placement changed after planning"
        )


def _pointer_parts(pointer: str) -> tuple[str, ...]:
    parts = pointer[1:].split("/")
    result = []
    for part in parts:
        result.append(part.replace("~1", "/").replace("~0", "~"))
    return tuple(result)


def _json_pointer_value(value: object, pointer: str, *, source: str) -> object:
    selected = value
    for part in _pointer_parts(pointer):
        if not isinstance(selected, dict) or part not in selected:
            raise ProjectReleaseError(
                "release.binding_invalid", f"missing JSON pointer {pointer} in {source}"
            )
        selected = selected[part]
    return selected


def _canonical_version(value: str, scheme: str) -> str:
    try:
        parsed = SemanticVersion.parse(value) if scheme == "semver" else Version(value)
    except (InvalidVersion, ValueError) as exc:
        raise ProjectReleaseError(
            "release.binding_invalid",
            f"invalid {scheme} version {value!r}",
        ) from exc
    canonical = str(parsed)
    if canonical != value:
        raise ProjectReleaseError(
            "release.binding_invalid",
            f"noncanonical {scheme} version {value!r}; use {canonical!r}",
        )
    return canonical


def _cargo_lock_versions(
    root: Path, binding: VersionBinding
) -> tuple[str, tuple[tuple[int, int, str], ...]]:
    """Locate unique source-free package versions without rewriting other TOML."""
    path = _binding_path(root, binding.path)
    try:
        text = path.read_bytes().decode("utf-8")
        parsed = tomllib.loads(text)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ProjectReleaseError(
            "release.binding_invalid", f"cannot parse Cargo lockfile {binding.path}"
        ) from exc
    packages = parsed.get("package")
    headers = list(
        re.finditer(r"(?m)^[ \t]*\[\[package\]\][ \t]*(?:#[^\r\n]*)?\r?$", text)
    )
    if (
        not isinstance(packages, list)
        or len(packages) != len(headers)
        or any(not isinstance(package, dict) for package in packages)
    ):
        raise ProjectReleaseError(
            "release.binding_invalid", "invalid Cargo package inventory"
        )
    if any(
        not isinstance(package.get("dependencies", []), list)
        or any(not isinstance(item, str) for item in package.get("dependencies", []))
        for package in packages
    ):
        raise ProjectReleaseError(
            "release.binding_invalid", "Cargo dependencies must be lists of strings"
        )
    spans = []
    for name in binding.selectors:
        matches = [
            (i, package)
            for i, package in enumerate(packages)
            if package.get("name") == name
        ]
        if len(matches) != 1 or matches[0][1].get("source") is not None:
            raise ProjectReleaseError(
                "release.binding_invalid",
                f"{binding.path} must contain one source-free package {name}",
            )
        if any(
            isinstance(dependency, str)
            and dependency.split(maxsplit=1)[:1] == [name]
            and len(dependency.split()) > 1
            for package in packages
            for dependency in package.get("dependencies", [])
        ):
            raise ProjectReleaseError(
                "release.binding_invalid",
                f"{binding.path} must use unqualified dependency references for {name}",
            )
        index, package = matches[0]
        start = headers[index].end()
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        block = text[start:end]
        versions = list(
            re.finditer(
                r"(?m)^[ \t]*version[ \t]*=[ \t]*([\"'])([^\"'\r\n]+)\1"
                r"[ \t]*(?:#[^\r\n]*)?\r?$",
                block,
            )
        )
        if len(versions) != 1 or versions[0].group(2) != package.get("version"):
            raise ProjectReleaseError(
                "release.binding_invalid",
                f"{binding.path} has an ambiguous version for {name}",
            )
        match = versions[0]
        _canonical_version(match.group(2), "semver")
        spans.append((start + match.start(2), start + match.end(2), match.group(2)))
    return text, tuple(spans)


def _binding_values(
    root: Path, binding: VersionBinding, *, version_scheme: str
) -> tuple[str, ...]:
    path = _binding_path(root, binding.path)
    if binding.format == "cargo-lock-package":
        _text, spans = _cargo_lock_versions(root, binding)
        raw = tuple(value for _start, _end, value in spans)
    elif binding.format == "json-pointer":
        value = _read_json(path, code="release.binding_invalid")
        raw = tuple(
            _json_pointer_value(value, pointer, source=binding.path)
            for pointer in binding.selectors
        )
    else:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ProjectReleaseError(
                "release.binding_invalid", f"cannot read {binding.path}"
            ) from exc
        raw_values = []
        for name in binding.selectors:
            indentation = r"[ \t]*" if binding.format == "quoted-constant" else ""
            pattern = re.compile(
                rf'(?m)^{indentation}{re.escape(name)} = ["\']([^"\']+)["\']$'
            )
            matches = pattern.findall(text)
            if len(matches) != 1:
                raise ProjectReleaseError(
                    "release.binding_invalid",
                    f"{binding.path} must define {name} exactly once",
                )
            raw_values.append(matches[0])
        raw = tuple(raw_values)
    result = []
    for index, item in enumerate(raw):
        if not isinstance(item, str):
            raise ProjectReleaseError(
                "release.binding_invalid",
                f"{binding.path} selector {binding.selectors[index]} is not a string",
            )
        try:
            result.append(_canonical_version(item, version_scheme))
        except ProjectReleaseError as exc:
            raise ProjectReleaseError(
                exc.code, f"{binding.path} contains {exc.message}"
            ) from exc
    return tuple(result)


def current_release_version(root: Path, policy: ReleasePolicy) -> str:
    values = tuple(
        value
        for binding in (policy.version_authority, *policy.version_mirrors)
        for value in _binding_values(
            root, binding, version_scheme=policy.version_scheme
        )
    )
    if not values or len(set(values)) != 1:
        raise ProjectReleaseError(
            "release.version_mismatch",
            "declared release version authorities do not agree",
        )
    return values[0]


_STRICT_CI_GIT_READS: ContextVar[bool] = ContextVar(
    "strict_ci_git_reads", default=False
)


def _strict_ci_observation(operation):
    @wraps(operation)
    def observe(project, *arguments, **options):
        _, policy = load_release_policy(project)
        strict = _strict_ci_coverage(policy)
        if strict:
            _require_strict_git_scope()
        token = _STRICT_CI_GIT_READS.set(strict)
        try:
            return operation(project, *arguments, **options)
        finally:
            _STRICT_CI_GIT_READS.reset(token)

    return observe


def _require_strict_git_scope():
    from literate_ai.adapters.native_project_bootstrap import _require_actual_git_scope

    try:
        _require_actual_git_scope()
    except ValueError as exc:
        raise ProjectReleaseError(
            "release.ci_coverage_source_stale",
            "strict coverage requires actual worktree Git state",
        ) from exc


def _git(
    root: Path, *arguments: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    try:
        return run_with_tree_kill(
            (
                "git",
                "-C",
                str(root),
                *(
                    ("--no-optional-locks", "--no-replace-objects", "--no-lazy-fetch")
                    if _STRICT_CI_GIT_READS.get()
                    else ()
                ),
                *arguments,
            ),
            check=check,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProjectReleaseError(
            "release.git_failed", f"Git operation failed: {' '.join(arguments)}"
        ) from exc


def _git_snapshot(root: Path, *, read_only: bool = False) -> dict[str, object]:
    if read_only:
        _require_strict_git_scope()
        entries = _git(
            root,
            "--no-optional-locks",
            "--no-replace-objects",
            "--no-lazy-fetch",
            "ls-files",
            "-v",
            "-z",
        ).stdout
        if any(
            row and (row[0].islower() or row[0] == "S") for row in entries.split("\0")
        ):
            raise ProjectReleaseError(
                "release.ci_coverage_source_stale",
                "strict coverage refuses assume-unchanged or skip-worktree flags",
            )
    prefix = (
        ("--no-optional-locks", "--no-replace-objects", "--no-lazy-fetch")
        if read_only
        else ()
    )
    head = _git(root, *prefix, "rev-parse", "HEAD").stdout.strip()
    branch = _git(root, *prefix, "symbolic-ref", "--short", "HEAD").stdout.strip()
    status = tuple(
        line
        for line in _git(
            root, *prefix, "status", "--porcelain=v1", "--untracked-files=all"
        ).stdout.splitlines()
        if line
    )
    return {
        "head": head,
        "branch": branch,
        "clean": not status,
        "changes": list(status),
    }


def release_line_for_version(version: str, *, scheme: str) -> str:
    """Return the ``release/<major>.<minor>.x`` line that must own ``version``."""

    canonical = _canonical_version(version, scheme)
    if scheme == "semver":
        parsed = SemanticVersion.parse(canonical)
        return f"release/{parsed.major}.{parsed.minor}.x"
    parsed = Version(canonical)
    parts = (*parsed.release, 0, 0)
    return f"release/{parts[0]}.{parts[1]}.x"


def _plan_cut_branch(plan: dict[str, Any]) -> str:
    """Branch that must own check and publish for ``plan``."""

    release_line = plan.get("release_line")
    if isinstance(release_line, dict):
        name = release_line.get("name")
        if isinstance(name, str) and name:
            return name
    return str(plan["source_branch"])


def _release_line_exists(root: Path, policy: ReleasePolicy, name: str) -> bool:
    if _branch_exists(root, name):
        return True
    tracking = _git(
        root,
        "rev-parse",
        "--verify",
        "--quiet",
        f"refs/remotes/{policy.remote}/{name}",
        check=False,
    )
    if tracking.returncode == 0:
        return True
    return _remote_branch_revision(root, policy.remote, name) is not None


def _resolve_release_line_plan(
    root: Path, policy: ReleasePolicy, *, branch: str, version: str
) -> dict[str, object] | None:
    """Bind the cut line for every read-only release plan.

    A missing line is recorded with ``create: true`` so ``prepare`` can cut it.
    An existing line cannot be recut from the default branch.
    """

    repository_policy = _repository_policy(root)
    default_branch = getattr(repository_policy, "default_branch", policy.default_branch)
    expected = release_line_for_version(version, scheme=policy.version_scheme)
    if branch == expected:
        return {"name": expected, "create": False}
    if branch == default_branch:
        if _release_line_exists(root, policy, expected):
            raise ProjectReleaseError(
                "release.default_branch_cut_forbidden",
                f"{expected!r} already exists; check it out and plan there "
                "(backport onto that line first)",
            )
        return {"name": expected, "create": True}
    raise ProjectReleaseError(
        "release.branch_not_release_line",
        f"checked-out branch {branch!r} is not the release line {expected!r} "
        f"for version {version}",
    )


def _major_minor_tuple(version: str, scheme: str) -> tuple[int, int]:
    canonical = _canonical_version(version, scheme)
    if scheme == "semver":
        parsed = SemanticVersion.parse(canonical)
        return parsed.major, parsed.minor
    parsed = Version(canonical)
    parts = (*parsed.release, 0, 0)
    return int(parts[0]), int(parts[1])


def _version_on_ref(root: Path, policy: ReleasePolicy, ref: str) -> str | None:
    """Read the policy's version_authority at an arbitrary Git ref without checkout."""
    binding = policy.version_authority
    completed = _git(root, "show", f"{ref}:{binding.path}", check=False)
    if completed.returncode != 0:
        return None
    text = completed.stdout
    try:
        if binding.format == "json-pointer":
            document = json.loads(text)
            value = _json_pointer_value(
                document, binding.selectors[0], source=f"{ref}:{binding.path}"
            )
            return _canonical_version(str(value), policy.version_scheme)
        if binding.format == "python-constant":
            match = re.search(
                rf"^{re.escape(binding.selectors[0])}\s*=\s*['\"]([^'\"]+)['\"]",
                text,
                re.MULTILINE,
            )
            if match is None:
                return None
            return _canonical_version(match.group(1), policy.version_scheme)
        if binding.format == "quoted-constant":
            match = re.search(
                rf"^\s*{re.escape(binding.selectors[0])}\s*=\s*\"([^\"]+)\"",
                text,
                re.MULTILINE,
            )
            if match is None:
                return None
            return _canonical_version(match.group(1), policy.version_scheme)
    except (ValueError, ProjectReleaseError):
        return None
    return None


def _sibling_release_lines(
    root: Path, policy: ReleasePolicy, *, current_branch: str
) -> tuple[str, ...]:
    """List other local or remote release/<M>.<m>.x branches without mutation."""
    lines: set[str] = set()
    for namespace, strip_prefix in (
        ("refs/heads/release/", "refs/heads/"),
        (f"refs/remotes/{policy.remote}/release/", f"refs/remotes/{policy.remote}/"),
    ):
        completed = _git(
            root,
            "for-each-ref",
            "--format=%(refname)",
            namespace,
            check=False,
        )
        if completed.returncode != 0:
            continue
        for raw in completed.stdout.splitlines():
            ref = raw.strip()
            if not ref.startswith(strip_prefix):
                continue
            name = ref[len(strip_prefix) :]
            if _RELEASE_LINE.fullmatch(name) and name != current_branch:
                lines.add(name)
    return tuple(sorted(lines))


def _validate_parallel_release_line_isolation(
    root: Path,
    policy: ReleasePolicy,
    *,
    branch: str,
    current: str,
    next_version: str,
) -> dict[str, object]:
    """Verify release-line branches do not leak future-line version mirrors."""
    match = _RELEASE_LINE.fullmatch(branch)
    if match is not None:
        line_mm = (int(match.group(1)), int(match.group(2)))
        current_mm = _major_minor_tuple(current, policy.version_scheme)
        if current_mm > line_mm:
            raise ProjectReleaseError(
                "release.version_mirror_contamination",
                f"branch {branch!r} carries future version {current} outside "
                f"release/{line_mm[0]}.{line_mm[1]}.x",
            )
    siblings = _sibling_release_lines(root, policy, current_branch=branch)
    return {
        "branch": branch,
        "other_release_lines": list(siblings),
        "version_mirror_isolated": True,
    }


def _require_stable_cut_contains_default_branch(
    root: Path,
    policy: ReleasePolicy,
    *,
    release_class: str,
    candidate_revision: str,
    version: str | None = None,
) -> None:
    """Keep a first stable line cut from omitting current release-intent trunk work.

    Patch lines deliberately select bounded fixes and therefore need not contain
    unrelated newer default-branch work. A schema-v2 initial, major, or minor cut is
    different: while repository policy is in its pre-release state, the release line
    must contain the live remote default branch at every release phase — UNLESS
    ``release_train.parallel_release_lines`` is enabled and the remote default
    branch has already advanced to a strictly newer major.minor line (e.g. main
    advanced to 1.5.0 while release/1.4.x converges 1.4.0).
    """

    if (
        policy.schema != RELEASE_POLICY_SCHEMA
        or release_class not in {"initial", "major", "minor"}
        or policy.default_branch is None
    ):
        return
    default_revision = _remote_branch_revision(
        root, policy.remote, policy.default_branch
    )
    if default_revision is None:
        raise ProjectReleaseError(
            "release.default_branch_unavailable",
            f"remote default branch {policy.default_branch!r} is unavailable",
        )
    available = _git(
        root,
        "cat-file",
        "-e",
        f"{default_revision}^{{commit}}",
        check=False,
    )
    if available.returncode:
        raise ProjectReleaseError(
            "release.default_branch_unavailable",
            f"remote default branch {policy.default_branch!r} advanced to an "
            "unfetched revision; fetch it and re-plan",
        )
    if (
        policy.release_train is not None
        and policy.release_train.parallel_release_lines
        and version is not None
    ):
        default_version = _version_on_ref(root, policy, default_revision)
        if default_version is not None and _major_minor_tuple(
            default_version, policy.version_scheme
        ) > _major_minor_tuple(version, policy.version_scheme):
            return
    ancestor = _git(
        root,
        "merge-base",
        "--is-ancestor",
        default_revision,
        candidate_revision,
        check=False,
    )
    if ancestor.returncode:
        raise ProjectReleaseError(
            "release.release_line_behind_default",
            f"first stable {release_class} candidate does not contain current "
            f"{policy.default_branch!r}; backport or merge the approved release "
            "work and re-plan",
        )


def _require_release_line(policy: ReleasePolicy, *, branch: str, version: str) -> None:
    """Require the version's release line, including for historical policies."""

    expected = release_line_for_version(version, scheme=policy.version_scheme)
    if branch == policy.default_branch:
        raise ProjectReleaseError(
            "release.default_branch_cut_forbidden",
            f"cannot prepare, check, or publish on {policy.default_branch!r}; "
            f"the cut belongs on {expected!r}",
        )
    if branch != expected:
        raise ProjectReleaseError(
            "release.branch_not_release_line",
            f"checked-out branch {branch!r} is not the release line {expected!r} "
            f"for version {version}",
        )


def _require_prepared_release_names(
    policy: ReleasePolicy, prepared: dict[str, Any]
) -> None:
    version = _canonical_version(str(prepared["version"]), policy.version_scheme)
    _require_release_line(policy, branch=str(prepared["branch"]), version=version)
    if (
        prepared["version"] != version
        or prepared["tag"] != f"{policy.tag_prefix}{version}"
    ):
        raise ProjectReleaseError(
            "release.prepared_tag_mismatch",
            "prepared tag does not match the policy's canonical release version",
        )


def _ensure_release_line_checkout(
    root: Path,
    policy: ReleasePolicy,
    plan: dict[str, Any],
    *,
    branch: str,
) -> str | None:
    """Create and check out a planned new line. Return its name, or ``None``."""

    expected = release_line_for_version(
        str(plan["next_version"]), scheme=policy.version_scheme
    )
    release_line = plan.get("release_line")
    if not isinstance(release_line, dict):
        _require_release_line(policy, branch=branch, version=str(plan["next_version"]))
        return None
    name = release_line.get("name")
    if name != expected:
        raise ProjectReleaseError(
            "release.plan_stale",
            "planned release line does not match the planned version",
        )
    if release_line.get("create") is True:
        if branch != policy.default_branch:
            raise ProjectReleaseError(
                "release.plan_stale",
                "creating a release line requires the default-branch checkout "
                "from the plan",
            )
        if _release_line_exists(root, policy, expected):
            raise ProjectReleaseError(
                "release.branch_exists",
                f"{expected!r} already exists; check it out and re-plan",
            )
        _git(root, "checkout", "-b", expected)
        return expected
    _require_release_line(policy, branch=branch, version=str(plan["next_version"]))
    return None


def _unwind_created_release_line(root: Path, *, default_branch: str, name: str) -> None:
    snapshot = _git_snapshot(root)
    if not snapshot["clean"] or snapshot["branch"] != name:
        return
    _git(root, "checkout", default_branch)
    _git(root, "branch", "-d", name)


def _is_prerelease(value: str, scheme: str) -> bool:
    if scheme == "semver":
        return bool(SemanticVersion.parse(value).prerelease)
    return Version(value).is_prerelease


def _next_version(
    current: str, transition: str, explicit: str | None, *, scheme: str
) -> str:
    """Compute the next release version.

    An explicit ``--version`` equal to the declared current version is allowed
    so an already-bumped, still-untagged line can be planned. A lower explicit
    version is not forward. Callers that plan a release still reject a version
    that already has a tag.
    """
    value = SemanticVersion.parse(current) if scheme == "semver" else Version(current)
    if transition in {"explicit", "prerelease"}:
        if explicit is None:
            raise ProjectReleaseError(
                "release.version_required",
                f"{transition} transition requires --version",
            )
        canonical = _canonical_version(explicit, scheme)
        candidate = (
            SemanticVersion.parse(canonical)
            if scheme == "semver"
            else Version(canonical)
        )
        if transition == "prerelease" and not _is_prerelease(canonical, scheme):
            raise ProjectReleaseError(
                "release.version_required",
                "prerelease transition requires a prerelease --version",
            )
    elif transition == "patch":
        if scheme == "semver":
            candidate = SemanticVersion(value.major, value.minor, value.patch + 1)
        else:
            release = (*value.release, 0, 0, 0)[:3]
            candidate = Version(f"{release[0]}.{release[1]}.{release[2] + 1}")
    elif transition == "minor":
        if scheme == "semver":
            candidate = SemanticVersion(value.major, value.minor + 1, 0)
        else:
            release = (*value.release, 0, 0)[:2]
            candidate = Version(f"{release[0]}.{release[1] + 1}.0")
    elif transition == "major":
        if scheme == "semver":
            candidate = SemanticVersion(value.major + 1, 0, 0)
        else:
            candidate = Version(f"{value.release[0] + 1}.0.0")
    else:
        raise ProjectReleaseError("release.version_required", "unsupported transition")
    if candidate < value:
        raise ProjectReleaseError(
            "release.version_not_forward", "release version must increase precedence"
        )
    return str(candidate)


def _validate_standalone_release_train_goals(
    root: Path,
    policy: ReleasePolicy,
    *,
    version: str,
) -> dict[str, object] | None:
    """Validate release-train WIP cap and scope freeze when no forge sweep runs."""
    train = policy.release_train
    if train is None or train.roadmap_goal_manifest is None:
        return None
    from literate_ai.release_contributions import (
        ReleaseContributionsError,
        require_release_contributions_ready,
        validate_release_roadmap_goals,
    )

    try:
        roadmap_goals = validate_release_roadmap_goals(
            root,
            release=version,
            manifest_path=train.roadmap_goal_manifest,
            release_train=train.to_dict(),
        )
        require_release_contributions_ready({"roadmap_goals": roadmap_goals})
    except ReleaseContributionsError as exc:
        raise ProjectReleaseError(exc.code, exc.message) from exc
    return roadmap_goals


def create_release_plan(
    project: Path,
    *,
    transition: str,
    explicit_version: str | None,
    dry_run: bool = False,
) -> dict[str, object]:
    root, policy = load_release_policy(project)
    _require_semver_release(policy)
    current = current_release_version(root, policy)
    if (
        transition == "explicit"
        and explicit_version is not None
        and _is_prerelease(
            _canonical_version(explicit_version, policy.version_scheme),
            policy.version_scheme,
        )
    ):
        transition = "prerelease"
    if transition not in policy.allowed_transitions:
        raise ProjectReleaseError(
            "release.transition_forbidden",
            f"policy does not allow transition {transition!r}",
        )
    next_version = _next_version(
        current,
        transition,
        explicit_version,
        scheme=policy.version_scheme,
    )
    pre_release_state_ready = True
    if policy.schema == RELEASE_POLICY_SCHEMA:
        if dry_run:
            try:
                _require_pre_release_target(root, policy, next_version)
            except ProjectReleaseError as exc:
                if exc.code == "release.state_mismatch":
                    pre_release_state_ready = False
                else:
                    raise
        else:
            _require_pre_release_target(root, policy, next_version)
    released = _released_tag_versions(root, policy)
    canonical_next = _canonical_version(next_version, policy.version_scheme)
    if canonical_next in released:
        raise ProjectReleaseError(
            "release.tag_exists",
            f"release tag already exists: {policy.tag_prefix}{canonical_next}",
        )
    snapshot = _git_snapshot(root)
    isolation = _validate_parallel_release_line_isolation(
        root,
        policy,
        branch=str(snapshot["branch"]),
        current=current,
        next_version=next_version,
    )
    release_class, stable_predecessor = _derived_release_class(
        next_version, released, scheme=policy.version_scheme
    )
    _require_stable_cut_contains_default_branch(
        root,
        policy,
        release_class=release_class,
        candidate_revision=str(snapshot["head"]),
        version=next_version,
    )
    contributions = _release_contribution_summary(root, policy, version=next_version)
    standalone_goals = (
        None
        if contributions is not None
        else _validate_standalone_release_train_goals(
            root, policy, version=next_version
        )
    )
    collateral = _required_release_collateral(
        root,
        policy,
        version=next_version,
        release_class=release_class,
        revision=str(snapshot["head"]),
    )
    release_line = _resolve_release_line_plan(
        root,
        policy,
        branch=str(snapshot["branch"]),
        version=next_version,
    )
    bindings = (policy.version_authority, *policy.version_mirrors)
    result: dict[str, object] = {
        "schema": RELEASE_PLAN_SCHEMA,
        "policy_identity": policy.identity,
        "source_revision": snapshot["head"],
        "source_branch": snapshot["branch"],
        "source_clean": snapshot["clean"],
        "source_changes": snapshot["changes"],
        "transition": transition,
        "release_class": release_class,
        "stable_predecessor": stable_predecessor,
        "current_version": current,
        "next_version": next_version,
        "tag": f"{policy.tag_prefix}{next_version}",
        "version_bindings": [item.to_dict() for item in bindings],
        "gate": {
            "argv": list(policy.gate_argv),
            "timeout_seconds": policy.gate_timeout_seconds,
        },
        "changelog": {
            "path": policy.changelog_path,
            "unreleased_heading": policy.unreleased_heading,
        },
        "remote": policy.remote,
        "provider": (
            None
            if policy.provider_kind is None
            else {
                "kind": policy.provider_kind,
                "repository": policy.provider_repository,
            }
        ),
        "collateral": collateral,
    }
    if dry_run:
        result["dry_run"] = True
    if contributions is not None:
        result["contributions"] = contributions
    if policy.release_train is not None or dry_run:
        train_goals_meta = None
        if isinstance(contributions, dict) and isinstance(
            contributions.get("roadmap_goals"), dict
        ):
            train_goals_meta = contributions["roadmap_goals"].get("release_train")
        elif isinstance(standalone_goals, dict):
            train_goals_meta = standalone_goals.get("release_train")
        result["release_train"] = {
            "parallel_release_lines": (
                policy.release_train.parallel_release_lines
                if policy.release_train is not None
                else False
            ),
            "other_release_lines": isolation["other_release_lines"],
            "version_mirror_isolated": isolation["version_mirror_isolated"],
            "pre_release_state_ready": pre_release_state_ready,
            **(
                {
                    "active_blocking_goals": train_goals_meta["active_blocking_goals"],
                    "effective_blocking_goals": train_goals_meta[
                        "effective_blocking_goals"
                    ],
                    "max_blocking_goals": train_goals_meta["max_blocking_goals"],
                    "scope_frozen": train_goals_meta["scope_frozen"],
                    "default_next_milestone": train_goals_meta[
                        "default_next_milestone"
                    ],
                }
                if isinstance(train_goals_meta, dict)
                else {}
            ),
        }
    if release_line is not None:
        result["release_line"] = release_line
    placement = _release_placement_identity(root, policy)
    if placement is not None:
        result["authority_placement_identity"] = placement
    result["identity"] = canonical_identity(result).uri
    return result


def _released_tag_versions(root: Path, policy: ReleasePolicy) -> tuple[str, ...]:
    """Every canonical version with a matching tag anywhere in the repository.

    Unlike ``current_release_version``, this deliberately does not require
    the tag to be an ancestor of any particular branch: a release cut on a
    release-line ``release/x.y.x`` branch, and never merged back,
    still counts as released.
    """

    completed = _git(root, "tag", "--list", f"{policy.tag_prefix}*")
    versions: list[str] = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line.startswith(policy.tag_prefix):
            continue
        candidate = line[len(policy.tag_prefix) :]
        try:
            versions.append(_canonical_version(candidate, policy.version_scheme))
        except ProjectReleaseError:
            continue
    return tuple(versions)


def _derived_release_class(
    next_version: str,
    released: tuple[str, ...],
    *,
    scheme: str,
) -> tuple[str, str | None]:
    """Classify against the highest stable tag, not the source version marker."""

    parse = SemanticVersion.parse if scheme == "semver" else Version
    candidate = parse(_canonical_version(next_version, scheme))
    stable = sorted(
        (
            parse(_canonical_version(value, scheme))
            for value in released
            if not _is_prerelease(value, scheme)
            and parse(_canonical_version(value, scheme)) < candidate
        ),
    )
    if not stable:
        return "initial", None
    predecessor = stable[-1]
    if isinstance(candidate, SemanticVersion):
        assert isinstance(predecessor, SemanticVersion)
        previous_release = (predecessor.major, predecessor.minor, predecessor.patch)
        next_release = (candidate.major, candidate.minor, candidate.patch)
    else:
        assert isinstance(predecessor, Version)
        previous_release = (*predecessor.release, 0, 0, 0)[:3]
        next_release = (*candidate.release, 0, 0, 0)[:3]
    if next_release[0] != previous_release[0]:
        release_class = "major"
    elif next_release[1] != previous_release[1]:
        release_class = "minor"
    else:
        release_class = "patch"
    return release_class, str(predecessor)


def _release_contribution_summary(
    root: Path,
    policy: ReleasePolicy,
    *,
    version: str,
) -> dict[str, object] | None:
    configured = policy.contributions
    if configured is None:
        return None
    from literate_ai.release_contributions import (
        ReleaseContributionsError,
        require_release_contributions_ready,
        sweep_release_contributions,
    )

    milestone = configured.current_milestone.replace("{version}", version)
    try:
        result = sweep_release_contributions(
            root,
            release=version,
            current_milestone=milestone,
            remote=policy.remote,
            default_branch=policy.default_branch or "main",
            roadmap_goal_manifest=configured.roadmap_goal_manifest,
            release_train=(
                None if policy.release_train is None else policy.release_train.to_dict()
            ),
        )
        require_release_contributions_ready(result)
    except ReleaseContributionsError as exc:
        raise ProjectReleaseError(exc.code, exc.message) from exc
    return {
        "schema": result["schema"],
        "identity": result["identity"],
        "release": version,
        "current_milestone": milestone,
        "issue_count": len(result["issues"]),
        "review_count": len(result["reviews"]),
        "branch_count": len(result["branches"]),
        "worktree_count": len(result["worktrees"]),
        "ready": True,
        **(
            {"roadmap_goals": result["roadmap_goals"]}
            if "roadmap_goals" in result
            else {}
        ),
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _required_release_collateral(
    root: Path,
    policy: ReleasePolicy,
    *,
    version: str,
    release_class: str,
    revision: str,
) -> list[dict[str, object]]:
    summaries: list[dict[str, object]] = []
    for deliverable in policy.collateral:
        is_required = (
            release_class in deliverable.required_for
            or version in deliverable.opt_in_releases
            or (
                policy.release_train is not None
                and version in policy.release_train.collateral_opt_in_releases
            )
        )
        if not is_required:
            continue
        report_path = _binding_path(root, deliverable.verification_report_path)
        report = _read_json(
            report_path, code="release.collateral_verification_unavailable"
        )
        if not isinstance(report, dict) or report.get("accepted") is not True:
            raise ProjectReleaseError(
                "release.collateral_verification_failed",
                f"collateral {deliverable.name!r} lacks an accepted local report",
            )
        receipt_path = _binding_path(root, deliverable.publication_receipt_path)
        receipt = _load_record(receipt_path, DOCUMENT_PAIR_PUBLICATION_SCHEMA)
        if (
            receipt.get("release_version") != version
            or receipt.get("complete") is not True
        ):
            raise ProjectReleaseError(
                "release.collateral_publication_stale",
                f"collateral {deliverable.name!r} is not published for {version}",
            )
        source_revision = receipt.get("source_revision")
        if not isinstance(source_revision, str):
            raise ProjectReleaseError(
                "release.collateral_publication_invalid",
                "collateral receipt has no source revision",
            )
        ancestor = _git(
            root,
            "merge-base",
            "--is-ancestor",
            source_revision,
            revision,
            check=False,
        )
        if ancestor.returncode:
            raise ProjectReleaseError(
                "release.collateral_publication_stale",
                "collateral publication does not descend into the release candidate",
            )
        source = receipt.get("source")
        members = receipt.get("members")
        exports = receipt.get("exports")
        if not all(isinstance(value, dict) for value in (source, members, exports)):
            raise ProjectReleaseError(
                "release.collateral_publication_invalid",
                "collateral receipt omits source, member, or export evidence",
            )
        artifact_paths = {
            "presentation": deliverable.presentation_path,
            "narrative": deliverable.narrative_path,
        }
        resource_ids = {
            "presentation": deliverable.presentation_resource_id,
            "narrative": deliverable.narrative_resource_id,
        }
        artifact_summary: dict[str, object] = {}
        for member in ("presentation", "narrative"):
            artifact_path = _binding_path(root, artifact_paths[member])
            source_record = source.get(member)
            member_record = members.get(member)
            export_record = exports.get(member)
            digest = _sha256_file(artifact_path)
            if (
                not isinstance(source_record, dict)
                or source_record.get("path") != artifact_paths[member]
                or source_record.get("sha256") != digest
                or not isinstance(member_record, dict)
                or member_record.get("id") != resource_ids[member]
                or member_record.get("updated") is not True
                or not isinstance(export_record, dict)
                or not isinstance(export_record.get("sha256"), str)
            ):
                raise ProjectReleaseError(
                    "release.collateral_publication_mismatch",
                    f"collateral {deliverable.name!r} {member} evidence "
                    "mismatches policy",
                )
            artifact_summary[member] = {
                "path": artifact_paths[member],
                "bytes": artifact_path.stat().st_size,
                "sha256": digest,
                "resource_id": resource_ids[member],
                "export_sha256": export_record["sha256"],
            }
        account = receipt.get("account")
        if not isinstance(account, str) or not account:
            raise ProjectReleaseError(
                "release.collateral_publication_invalid",
                "collateral publication receipt omits the active account",
            )
        summaries.append(
            {
                "kind": "document-pair",
                "name": deliverable.name,
                "ecosystem": deliverable.ecosystem,
                "release_class": release_class,
                "account": account,
                "source_revision": source_revision,
                "verification_identity": canonical_identity(report).uri,
                "publication_identity": receipt["identity"],
                "artifacts": artifact_summary,
            }
        )
    return summaries


def _revalidate_release_closure(
    root: Path,
    policy: ReleasePolicy,
    record: dict[str, Any],
    *,
    revision: str,
    require_default_branch_ancestry: bool,
) -> dict[str, object] | None:
    version = str(record.get("next_version") or record.get("version") or "")
    release_class = record.get("release_class")
    if not isinstance(release_class, str):
        if policy.contributions is not None or policy.collateral:
            raise ProjectReleaseError(
                "release.plan_stale",
                "release closure policy requires a release-classified plan",
            )
        return None
    if require_default_branch_ancestry:
        _require_stable_cut_contains_default_branch(
            root,
            policy,
            release_class=release_class,
            candidate_revision=revision,
            version=version or None,
        )
    contributions = _release_contribution_summary(root, policy, version=version)
    if contributions is None:
        _validate_standalone_release_train_goals(root, policy, version=version)
    collateral = _required_release_collateral(
        root,
        policy,
        version=version,
        release_class=release_class,
        revision=revision,
    )
    if record.get("collateral", []) != collateral:
        raise ProjectReleaseError(
            "release.collateral_stale",
            "release collateral differs from the planned verified publication",
        )
    return contributions


def _max_version(values: tuple[str, ...], *, scheme: str) -> str:
    def key(value: str) -> SemanticVersion | Version:
        return SemanticVersion.parse(value) if scheme == "semver" else Version(value)

    return max(values, key=key)


def advance_default_branch_version(
    project: Path,
    *,
    branch: str,
    transition: str,
    explicit_version: str | None,
) -> dict[str, object]:
    """Advance the checked-out branch's version past every released tag.

    A release is frequently cut on a release-line ``release/x.y.x`` branch
    and never merged back into the project's default branch, so that
    branch's own version authority/mirrors can silently lag behind every
    release that has actually shipped -- this repository's own ``main`` sat
    at ``0.4.1`` through the ``0.5.0`` and ``0.5.1`` releases before this
    command existed. This finds the highest version among every tag
    matching the policy's tag prefix (not required to be an ancestor of
    ``branch``) and the branch's own current version, then advances the
    version authority/mirrors past whichever is greater using the same
    transition semantics as ``litai release plan``.

    The caller must already have ``branch`` checked out clean; like
    ``prepare_release``, this only writes the declared files -- it never
    commits or pushes, so the caller reviews and commits the diff.
    """

    root, policy = load_release_policy(project)
    _require_semver_release(policy)
    snapshot = _git_snapshot(root)
    if not snapshot["clean"]:
        raise ProjectReleaseError(
            "release.prepare_dirty",
            "advancing the default branch version requires a clean working tree",
        )
    if snapshot["branch"] != branch:
        raise ProjectReleaseError(
            "release.branch_mismatch",
            f"checked-out branch {snapshot['branch']!r} does not match "
            f"--branch {branch!r}; check out {branch!r} first",
        )
    current = current_release_version(root, policy)
    released = _released_tag_versions(root, policy)
    base = _max_version((current, *released), scheme=policy.version_scheme)
    if (
        transition == "explicit"
        and explicit_version is not None
        and _is_prerelease(
            _canonical_version(explicit_version, policy.version_scheme),
            policy.version_scheme,
        )
    ):
        transition = "prerelease"
    if transition not in policy.allowed_transitions:
        raise ProjectReleaseError(
            "release.transition_forbidden",
            f"policy does not allow transition {transition!r}",
        )
    next_version = _next_version(
        base, transition, explicit_version, scheme=policy.version_scheme
    )
    rendered = tuple(
        _render_binding(
            root,
            binding,
            current,
            next_version,
            version_scheme=policy.version_scheme,
        )
        for binding in (policy.version_authority, *policy.version_mirrors)
    )
    _write_transaction(rendered)
    refreshed_documentation = (
        _refresh_documentation_authority(root, policy)
        if policy.documentation_authority_paths
        else ()
    )
    return {
        "schema": "literate-ai/release-branch-advance@1",
        "branch": branch,
        "previous_version": current,
        "highest_released_version": _max_version(released, scheme=policy.version_scheme)
        if released
        else None,
        "next_version": next_version,
        "changed_paths": sorted(
            {
                *_version_binding_paths(root, policy),
                *(str(path.relative_to(root)) for path in refreshed_documentation),
            }
        ),
        "next_action": (
            "review and commit the declared version authority; "
            "this command never commits or pushes"
        ),
    }


_BRANCH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def _branch_exists(root: Path, branch: str) -> bool:
    completed = _git(
        root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False
    )
    return completed.returncode == 0


def _resolve_revision(root: Path, ref: str) -> str:
    completed = _git(root, "rev-parse", "--verify", ref, check=False)
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ProjectReleaseError(
            "release.backport_ref_unknown", f"unknown revision: {ref}"
        )
    return completed.stdout.strip()


def _git_in(
    directory: Path, *arguments: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ("git", "-C", str(directory), *arguments),
            check=check,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProjectReleaseError(
            "release.git_failed", f"Git operation failed: {' '.join(arguments)}"
        ) from exc


def backport_commits(
    project: Path,
    *,
    commits: tuple[str, ...],
    to_branch: str,
    create_from: str | None,
    actor: str | None = None,
    break_glass_reason: str | None = None,
) -> dict[str, object]:
    """Cherry-pick already-landed commits onto a release branch.

    Implements the fix-forward-then-cherry-pick model from
    docs/history/roadmap/release-branching-model.md: the commit must already exist
    (typically on `main`); this only replays it onto `to_branch`, creating
    that branch from `create_from` first if it does not exist yet.
    """
    root = _project_root(project)
    policy: ReleasePolicy | None = None
    if _release_policy_path(root).is_file():
        _policy_root, policy = load_release_policy(root)
    authorization: dict[str, str | None] | None = None
    if policy is not None and policy.schema == RELEASE_POLICY_SCHEMA:
        _repository_state(root)
        authorization = _authorize(
            root,
            policy,
            actor=actor,
            operation="release backport",
            allow_break_glass=True,
            break_glass_reason=break_glass_reason,
        )
    if not commits:
        raise ProjectReleaseError(
            "release.backport_commits_required", "at least one commit is required"
        )
    if not _BRANCH_NAME.fullmatch(to_branch):
        raise ProjectReleaseError(
            "release.backport_branch_invalid", "branch name is not a safe identifier"
        )
    if policy is not None and not _RELEASE_LINE.fullmatch(to_branch):
        raise ProjectReleaseError(
            "release.backport_branch_invalid",
            "backports must target release/<major>.<minor>.x",
        )

    resolved_commits = tuple(_resolve_revision(root, commit) for commit in commits)
    if policy is not None and policy.default_branch is not None:
        default_revision = _resolve_revision(root, policy.default_branch)
        for commit in resolved_commits:
            if _git(
                root,
                "merge-base",
                "--is-ancestor",
                commit,
                default_revision,
                check=False,
            ).returncode:
                raise ProjectReleaseError(
                    "release.backport_not_on_default_branch",
                    f"backport source {commit} is not on {policy.default_branch}",
                )

    created = False
    if not _branch_exists(root, to_branch):
        if authorization is not None and authorization["mode"] == "break-glass":
            raise ProjectReleaseError(
                "release.backport_branch_missing",
                "break-glass backports require an existing release line",
            )
        if create_from is None:
            raise ProjectReleaseError(
                "release.backport_branch_missing",
                f"branch {to_branch!r} does not exist; pass create_from to create it",
            )
        from_revision = _resolve_revision(root, create_from)
        _git(root, "branch", to_branch, from_revision)
        created = True

    picked: list[dict[str, object]] = []
    from literate_ai.adapters.project_worktrees import (
        ProjectWorktreeError,
        ensure_worktree_root_excluded,
        reserve_project_worktree,
    )

    try:
        reservation_cm = reserve_project_worktree(
            root,
            purpose=f"release-backport-{to_branch}",
            branch_or_revision=to_branch,
        )
    except ProjectWorktreeError as exc:
        raise ProjectReleaseError(
            "release.worktree_placement_failed",
            f"could not reserve project-scoped backport worktree: {exc}",
        ) from exc
    with reservation_cm as reservation:
        ensure_worktree_root_excluded(reservation.location)
        worktree = reservation.path
        _git(root, "worktree", "add", str(worktree), to_branch)
        try:
            for original in resolved_commits:
                completed = _git_in(
                    worktree, "cherry-pick", "-x", original, check=False
                )
                if completed.returncode != 0:
                    _git_in(worktree, "cherry-pick", "--abort", check=False)
                    raise ProjectReleaseError(
                        "release.backport_conflict",
                        f"cherry-pick of {original} onto {to_branch} conflicts; "
                        "resolve manually with git",
                    )
                picked_sha = _git_in(worktree, "rev-parse", "HEAD").stdout.strip()
                picked.append(
                    {"source_commit": original, "backport_commit": picked_sha}
                )
        finally:
            _git(root, "worktree", "remove", "--force", str(worktree), check=False)

    branch_head = (
        picked[-1]["backport_commit"] if picked else _resolve_revision(root, to_branch)
    )
    result: dict[str, object] = {
        "schema": RELEASE_BACKPORT_SCHEMA,
        "branch": to_branch,
        "branch_created": created,
        "created_from": create_from if created else None,
        "commits": picked,
        "branch_head": branch_head,
    }
    if authorization is not None:
        result["authorization"] = authorization
    return result


def backport_status(project: Path, *, branch: str, against: str) -> dict[str, object]:
    """Report which commits on `against` are missing from `branch`.

    Uses `git cherry`'s patch-id equivalence (not plain reachability) so a
    commit already replayed by `backport_commits` (which cherry-picks with
    `-x`, producing a different SHA with the same diff) correctly drops off
    the pending list.
    """
    root = _project_root(project)
    branch_revision = _resolve_revision(root, branch)
    against_revision = _resolve_revision(root, against)
    completed = _git(root, "cherry", branch, against)
    pending: list[dict[str, object]] = []
    for line in completed.stdout.splitlines():
        if not line or not line.startswith("+"):
            continue
        sha = line[2:].strip()
        subject = _git(root, "log", "-1", "--format=%s", sha).stdout.strip()
        touched = _git(
            root, "diff", "--name-only", f"{sha}^!", "--", "src", check=False
        ).stdout.strip()
        pending.append(
            {"commit": sha, "subject": subject, "touches_src": bool(touched)}
        )
    return {
        "schema": RELEASE_BACKPORT_STATUS_SCHEMA,
        "branch": branch,
        "branch_revision": branch_revision,
        "against": against,
        "against_revision": against_revision,
        "pending_commit_count": len(pending),
        "pending_commits": pending,
    }


def _load_record(path: Path, schema: str | tuple[str, ...]) -> dict[str, Any]:
    raw = _read_json(path.resolve(strict=True), code="release.record_unavailable")
    if isinstance(raw, dict) and raw.get("schema") == "literate-ai/cli-result@1":
        raw = raw.get("result")
    data = _mapping(raw, "release_record")
    accepted = (schema,) if isinstance(schema, str) else schema
    if data.get("schema") not in accepted:
        expected = accepted[0] if len(accepted) == 1 else " or ".join(accepted)
        raise ProjectReleaseError(
            "release.record_invalid", f"record must use schema {expected}"
        )
    identity = data.get("identity")
    without = {key: value for key, value in data.items() if key != "identity"}
    if identity != canonical_identity(without).uri:
        raise ProjectReleaseError(
            "release.record_invalid", "record identity does not match its content"
        )
    return data


def _replace_json_pointer(value: object, pointer: str, replacement: str) -> None:
    parts = _pointer_parts(pointer)
    selected = value
    for part in parts[:-1]:
        if not isinstance(selected, dict) or part not in selected:
            raise ProjectReleaseError(
                "release.binding_invalid", f"missing JSON pointer {pointer}"
            )
        selected = selected[part]
    if not isinstance(selected, dict) or parts[-1] not in selected:
        raise ProjectReleaseError(
            "release.binding_invalid", f"missing JSON pointer {pointer}"
        )
    selected[parts[-1]] = replacement


def _render_binding(
    root: Path,
    binding: VersionBinding,
    current: str,
    replacement: str,
    *,
    version_scheme: str,
) -> tuple[Path, str]:
    path = _binding_path(root, binding.path)
    values = _binding_values(root, binding, version_scheme=version_scheme)
    if any(value != current for value in values):
        raise ProjectReleaseError(
            "release.version_drift", f"{binding.path} changed after planning"
        )
    if binding.format == "cargo-lock-package":
        _canonical_version(replacement, "semver")
        text, spans = _cargo_lock_versions(root, binding)
        for start, end, _value in sorted(spans, reverse=True):
            text = text[:start] + replacement + text[end:]
        return path, text
    if binding.format == "json-pointer":
        value = _read_json(path, code="release.binding_invalid")
        for pointer in binding.selectors:
            _replace_json_pointer(value, pointer, replacement)
        return path, json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    text = path.read_text(encoding="utf-8")
    for name in binding.selectors:
        indentation = r"[ \t]*" if binding.format == "quoted-constant" else ""
        pattern = re.compile(
            rf"(?m)^({indentation}{re.escape(name)} = )"
            rf'(["\']){re.escape(current)}\2$'
        )
        text, count = pattern.subn(rf'\g<1>"{replacement}"', text)
        if count != 1:
            raise ProjectReleaseError(
                "release.version_drift", f"{binding.path} changed after planning"
            )
    return path, text


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.release-", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        with os.fdopen(descriptor, "wb") as output:
            fchmod = getattr(os, "fchmod", None)
            if fchmod is not None:
                fchmod(output.fileno(), mode)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _write_transaction(changes: tuple[tuple[Path, str], ...]) -> None:
    originals = {path: path.read_bytes() for path, _text in changes}
    written: list[Path] = []
    try:
        for path, text in changes:
            _atomic_write_text(path, text)
            written.append(path)
    except Exception as exc:
        rollback_failures: list[str] = []
        for path in reversed(written):
            try:
                _atomic_write_bytes(path, originals[path])
            except Exception:
                rollback_failures.append(path.name)
        detail = (
            "; rollback also failed for " + ", ".join(rollback_failures)
            if rollback_failures
            else ""
        )
        raise ProjectReleaseError(
            "release.prepare_write_failed",
            "release preparation could not atomically replace declared authority"
            + detail,
        ) from exc


def _refresh_documentation_authority(
    root: Path, policy: ReleasePolicy
) -> tuple[Path, ...]:
    """Refresh a stale documentation-authority marker after a version bump.

    Runs against on-disk content, so callers must invoke this only after the
    version/changelog bindings are already written: bumping the version
    authority is exactly what makes the marker stale, and the refreshed
    marker must bind the post-bump identity. Only refreshes a marker already
    declared in ``policy.documentation_authority_paths``; a missing or
    duplicate marker, or one recorded outside the declared scope, fails
    closed without modifying anything (see issue #55).
    """

    from literate_ai.adapters.project_validation import (
        FilesystemProjectValidationAdapter,
    )
    from literate_ai.application.project_authority import AUTHORITY_REVIEW_MARKER

    review = FilesystemProjectValidationAdapter().documentation_review(root)
    state = str(review["state"])
    if state == "current":
        return ()
    document = review.get("document")
    if (
        state != "stale"
        or not isinstance(document, str)
        or document not in policy.documentation_authority_paths
    ):
        raise ProjectReleaseError(
            "release.documentation_authority_unrecordable",
            "documentation authority marker is "
            + state
            + "; resolve it outside release preparation before retrying",
        )
    path = _binding_path(root, document)
    raw = path.read_bytes()
    expected = str(review["expected_marker"]).encode("ascii")
    updated, count = AUTHORITY_REVIEW_MARKER.subn(expected, raw)
    if count != 1:
        raise ProjectReleaseError(
            "release.documentation_authority_unrecordable",
            f"expected exactly one authority marker in {document}",
        )
    _atomic_write_bytes(path, updated)
    return (path,)


def _reviewed_documentation_authority_path(root: Path) -> str | None:
    """Return the sole validated marker document for legacy release policies.

    Policies created before ``documentation_authority`` existed cannot authorize
    prepare to rewrite the marker automatically. A release operator may still record
    the exact post-prepare marker explicitly; admit only the document that project
    validation identifies as containing that sole current or stale marker. The release
    gate remains responsible for requiring the marker to be current.
    """

    from literate_ai.adapters.project_validation import (
        FilesystemProjectValidationAdapter,
        ProjectValidationError,
    )

    try:
        review = FilesystemProjectValidationAdapter().documentation_review(root)
    except ProjectValidationError:
        return None
    state = review.get("state")
    document = review.get("document")
    if state not in {"current", "stale"} or not isinstance(document, str):
        return None
    return document


def _changelog_version_heading_count(text: str, version: object) -> int:
    heading = re.compile(rf"(?m)^## {re.escape(str(version))}(?:\s|$)")
    return len(heading.findall(text))


def _changelog_readme_markdown(policy: ReleasePolicy, version: str) -> str | None:
    """Tag-pinned README.md blob link for one published changelog section.

    Kept as the first line *under* the version heading so
    ``_changelog_version_heading_count`` and ``_changelog_release_notes`` can
    still match ``^## {version}(?:\\s|$)``. Relative README links are wrong
    for historical sections: they would follow whatever revision the reader
    currently has checked out.
    """
    if policy.provider_kind != "github" or not policy.provider_repository:
        return None
    tag = f"{policy.tag_prefix}{version}"
    url = f"https://github.com/{policy.provider_repository}/blob/{tag}/README.md"
    return f"[README.md]({url})"


def prepare_release(
    project: Path,
    plan_path: Path,
    *,
    actor: str | None = None,
    break_glass_reason: str | None = None,
) -> dict[str, object]:
    plan = _load_record(plan_path, RELEASE_PLAN_SCHEMA)
    if plan.get("dry_run") is True:
        raise ProjectReleaseError(
            "release.plan_dry_run_forbidden",
            "cannot prepare a dry-run release plan; generate a live plan first",
        )
    root, policy = load_release_policy(project)
    _require_release_placement(root, policy, plan)
    _require_semver_release(policy)
    authorization: dict[str, str | None] | None = None
    if policy.schema == RELEASE_POLICY_SCHEMA:
        _require_pre_release_target(root, policy, str(plan["next_version"]))
        authorization = _authorize(
            root,
            policy,
            actor=actor,
            operation="release preparation",
            allow_break_glass=plan["transition"] == "patch",
            break_glass_reason=break_glass_reason,
        )
        release_line = plan.get("release_line")
        if (
            authorization["mode"] == "break-glass"
            and isinstance(release_line, dict)
            and release_line.get("create") is True
        ):
            raise ProjectReleaseError(
                "release.break_glass_line_missing",
                "break-glass patch preparation requires an existing release line",
            )
    snapshot = _git_snapshot(root)
    if not snapshot["clean"]:
        raise ProjectReleaseError(
            "release.prepare_dirty", "prepare requires a clean working tree"
        )
    if (
        snapshot["head"] != plan["source_revision"]
        or snapshot["branch"] != plan["source_branch"]
    ):
        raise ProjectReleaseError(
            "release.plan_stale", "Git revision or branch changed after planning"
        )
    if policy.identity != plan["policy_identity"]:
        raise ProjectReleaseError(
            "release.plan_stale", "release policy changed after planning"
        )
    current = current_release_version(root, policy)
    if current != plan["current_version"]:
        raise ProjectReleaseError(
            "release.plan_stale", "release version changed after planning"
        )
    contributions = _revalidate_release_closure(
        root,
        policy,
        plan,
        revision=str(snapshot["head"]),
        require_default_branch_ancestry=True,
    )
    rendered = tuple(
        _render_binding(
            root,
            binding,
            current,
            str(plan["next_version"]),
            version_scheme=policy.version_scheme,
        )
        for binding in (policy.version_authority, *policy.version_mirrors)
    )
    changelog = _binding_path(root, policy.changelog_path)
    text = changelog.read_text(encoding="utf-8")
    if text.count(policy.unreleased_heading) != 1:
        raise ProjectReleaseError(
            "release.changelog_invalid",
            "changelog must contain the unreleased heading exactly once",
        )
    heading_count = _changelog_version_heading_count(text, plan["next_version"])
    if heading_count > 1 or (
        heading_count == 1 and plan["current_version"] != plan["next_version"]
    ):
        raise ProjectReleaseError(
            "release.changelog_invalid",
            f"changelog already contains a heading for version {plan['next_version']}",
        )
    if heading_count == 0:
        dated = f"## {plan['next_version']} - {datetime.now(UTC).date().isoformat()}"
        inserted = f"{policy.unreleased_heading}\n\n{dated}"
        readme = _changelog_readme_markdown(policy, str(plan["next_version"]))
        if readme is not None:
            inserted = f"{inserted}\n\n{readme}"
        text = text.replace(policy.unreleased_heading, inserted, 1)
    changes = (*rendered, (changelog, text))
    created_line: str | None = None
    placement_lock = (
        ProjectConfigurationStore.layout_lock(root)
        if "authority_placement_identity" in plan
        else nullcontext()
    )
    with placement_lock:
        _require_release_placement(root, policy, plan)
        try:
            created_line = _ensure_release_line_checkout(
                root, policy, plan, branch=str(snapshot["branch"])
            )
            _write_transaction(
                tuple(
                    (path, updated)
                    for path, updated in changes
                    if path.read_text(encoding="utf-8") != updated
                )
            )
            refreshed_documentation = (
                _refresh_documentation_authority(root, policy)
                if policy.documentation_authority_paths
                else ()
            )
        except Exception:
            if created_line is not None and policy.default_branch is not None:
                _unwind_created_release_line(
                    root, default_branch=policy.default_branch, name=created_line
                )
            raise
    cut = _plan_cut_branch(plan)
    result: dict[str, object] = {
        "schema": "literate-ai/release-preparation@1",
        "plan_identity": plan["identity"],
        "next_version": plan["next_version"],
        "branch": created_line or str(snapshot["branch"]),
        "release_line_created": created_line is not None,
        "release_class": plan.get("release_class"),
        "stable_predecessor": plan.get("stable_predecessor"),
        "collateral": plan.get("collateral", []),
        "changed_paths": sorted(
            {
                policy.changelog_path,
                *_version_binding_paths(root, policy),
                *(str(path.relative_to(root)) for path in refreshed_documentation),
            }
        ),
        "next_action": (
            f"review, validate, and commit the declared release authority on {cut}"
            if policy.default_branch is not None
            else "review, validate, and commit the declared release authority"
        ),
    }
    if authorization is not None:
        result["authorization"] = authorization
    if contributions is not None:
        result["contributions"] = contributions
    return result


def _digest_text(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _release_perf_build_root(root: Path) -> Path:
    configured = os.environ.get("OBJ_DIR", "").strip()
    if not configured:
        return ProjectConfigurationStore.context(root).framework_root / "_build"
    configured_path = Path(configured)
    return configured_path if configured_path.is_absolute() else root / configured_path


_GATE_FAILURE_DETAIL_BYTES = 2000

# Interpreter-resolution variables must never cross into the gate subprocess: a
# caller invoking `litai release check` through a wrapper that sets PYTHONPATH
# (e.g. `make release`, which needs it to import literate_ai from the source
# tree for its own invocation) would otherwise leak that into every command the
# gate spawns beneath it, making those commands resolve literate_ai from both
# the source tree and the installed distribution simultaneously. The gate is
# supposed to reproduce the same verdict regardless of how it was invoked; an
# environment that changes the verdict is a defect in the gate's isolation, not
# in the revision under release (see issue #65 / RELEASE-ENV-001).
_GATE_ENVIRONMENT_DENYLIST = frozenset({"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"})


def _gate_environment() -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in _GATE_ENVIRONMENT_DENYLIST
    }
    env.setdefault("LITAI_SESSION_ID", f"release-{os.getpid()}")
    return env


def _run_release_gate(
    root: Path,
    policy: ReleasePolicy,
    *,
    run: EvidenceRun | None = None,
    parent: str | None = None,
    argv: tuple[str, ...] | None = None,
    path: str = "release/gate",
) -> tuple[subprocess.CompletedProcess[str], str | None]:
    argv = policy.gate_argv if argv is None else argv
    try:
        context = (
            run.node(
                path,
                operation="release.gate",
                parent=parent,
                host={"kind": "legacy-local", "platform": sys.platform},
            )
            if run is not None
            else nullcontext()
        )
        with context as evidence_node:
            completed = record_subprocess(
                argv,
                cwd=root,
                run=run,
                parent=parent,
                path=path,
                operation="release.gate",
                timeout=policy.gate_timeout_seconds,
                environment=_gate_environment(),
                node=(
                    evidence_node if isinstance(evidence_node, EvidenceNode) else None
                ),
            )
        node_id = (
            evidence_node.node_id if isinstance(evidence_node, EvidenceNode) else None
        )
        return completed, node_id
    except subprocess.TimeoutExpired as exc:
        raise ProjectReleaseError(
            "release.gate_timeout",
            f"release gate exceeded {policy.gate_timeout_seconds} seconds",
        ) from exc
    except OSError as exc:
        raise ProjectReleaseError(
            "release.gate_unavailable", "release gate command could not be started"
        ) from exc


def _release_gate_failure_detail(
    completed: subprocess.CompletedProcess[str],
) -> str:
    """Summarize a failed gate without dumping its complete transcript."""

    for label, stream in (("stderr", completed.stderr), ("stdout", completed.stdout)):
        collapsed = " ".join((stream or "").split())
        if collapsed:
            return f"last {label}: {collapsed[-_GATE_FAILURE_DETAIL_BYTES:]}"
    return "the gate produced no output"


def _resolve_release_target(root: Path, explicit: str | None) -> str:
    """Resolve the release gate's execution target.

    Precedence: an explicit ``--target`` always wins; otherwise the project's
    declared ``ci_targets`` preference (first entry) is used when present;
    otherwise the release gate falls back to today's existing behavior of
    running directly on the machine that invoked ``litai release check``
    (reported in evidence as ``legacy-local`` to distinguish it from an
    explicitly dispatched private-fleet ``local`` target).
    """

    if explicit is not None:
        if explicit not in RELEASE_TARGETS:
            raise ProjectReleaseError(
                "release.target_invalid", f"unsupported release target: {explicit!r}"
            )
        return explicit
    try:
        project = discover_project(root)
    except (OSError, ValueError):
        project = None
    definition = getattr(project, "definition", None)
    ci_targets = getattr(definition, "ci_targets", ())
    if ci_targets:
        return ci_targets[0].target.value
    return "legacy-local"


def _select_release_workers(
    root: Path,
) -> tuple[tuple[ExecutionWorker, ...], tuple[dict[str, object], ...]]:
    """Select every SSH worker in the fleet the local target can dispatch to.

    Fails closed when the catalog is missing/invalid or declares no eligible
    worker. The declared gate command (``make release-check``) has no
    Windows-native equivalent today, so Windows SSH workers are recognized
    but excluded rather than attempted; each exclusion is returned with an
    explicit reason instead of silently vanishing from the fleet. POSIX
    workers are dispatched to in parallel, not ranked or subsetted, since
    a release gate that only some configured machines proved is incomplete
    evidence.
    """

    try:
        configured = resolve_worker_config_path(project_root=root)
        catalog = load_execution_worker_catalog(configured)
    except (ExecutionDispatchAdapterError, UserAssetPathError) as exc:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "the local target requires a configured private worker fleet "
            f"({WORKERS_CATALOG_FILE} in the user configuration root): {exc.message}",
        ) from exc
    ssh_workers = tuple(worker for worker in catalog.workers if worker.is_remote)
    if not ssh_workers:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "the local target requires at least one SSH worker declared in "
            f"{WORKERS_CATALOG_FILE}",
        )
    posix_workers = tuple(
        worker for worker in ssh_workers if worker.requirements.os_family != "windows"
    )
    excluded = tuple(
        {
            "worker_id": worker.worker_id,
            "endpoint": worker.endpoint,
            "reason": "release.windows_gate_unsupported",
        }
        for worker in ssh_workers
        if worker.requirements.os_family == "windows"
    )
    if not posix_workers:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "the local target requires at least one non-Windows SSH worker "
            f"declared in {WORKERS_CATALOG_FILE}; the declared gate has no "
            "Windows-native equivalent yet",
        )
    return posix_workers, excluded


def _redact_worker_dialog(text: str, endpoint: str | None) -> str:
    return text.replace(endpoint, "<worker-endpoint>") if endpoint else text


def _remote_live_gate_overlay(root: Path) -> dict[str, str]:
    """The live-test environment every worker gate runs with, or a release error."""

    from literate_ai.adapters.models.coding_cli import CodingCliError

    try:
        return remote_live_gate_overlay(
            try_resolve_live_test_selection(
                project_root=root,
                ignore_environment_pins=True,
                require_opencode=True,
            )
        )
    except CodingCliError as exc:
        raise ProjectReleaseError(
            "release.live_selection_unavailable",
            f"worker release gates need a remote live-test selection: {exc}",
        ) from exc


_WORKER_SYNC_TIMEOUT_SECONDS = 1800


def _sync_worker_checkout(
    root: Path,
    policy: ReleasePolicy,
    worker: ExecutionWorker,
    revision: str,
    runner: BoundedRemoteProcessRunner,
    *,
    windows: bool,
    evidence_node: EvidenceNode | None,
) -> ReleaseWorkerCheckout:
    """Verify ownership and transfer exactly the missing committed source."""
    assert worker.is_remote and worker.workspace is not None
    try:
        revision = exact_git_revision(revision)
        remote_origin = _git(
            root, "remote", "get-url", policy.remote, check=False
        ).stdout.strip()
        origin = release_worker_origin(root, remote_origin)
        identity_origin = release_worker_origin(
            root, remote_origin, include_ssh_user=True
        )
    except (OSError, ValueError) as exc:
        raise ProjectReleaseError(
            "release.worker_checkout_unsafe", "worker release provenance is invalid"
        ) from exc
    identity = canonical_identity(
        {
            "provider": policy.provider_kind,
            "repository": (policy.provider_repository or "").casefold(),
            "origin": identity_origin,
            "local_root": str(root.resolve()) if not origin else None,
        }
    ).digest
    checkout = ReleaseWorkerCheckout.create(worker.workspace, identity, windows=windows)
    if evidence_node is not None:
        evidence_node.add_pins(
            release_checkout=checkout.directory,
            checkout_identity=identity,
            checkout_reservation=checkout.token,
            checkout_state="uncertain",
        )
    timeout = min(_WORKER_SYNC_TIMEOUT_SECONDS, policy.gate_timeout_seconds)
    transcript: list[str] = []

    def remote(command: str, step: str) -> str:
        try:
            completed = runner.run(
                remote_execute_arguments(
                    worker,
                    command,
                    timeout,
                    login_shell=not windows,
                ),
                cwd=root,
                timeout_seconds=timeout,
            )
        except SshTransportError as exc:
            transcript.append(f"{step}: {exc.message}")
            raise ProjectReleaseError(
                "release.worker_unreachable",
                f"worker {worker.worker_id!r} is unreachable: {exc.message}",
            ) from exc
        stdout = completed.stdout.decode("utf-8", errors="replace")
        stderr = completed.stderr.decode("utf-8", errors="replace")
        transcript.append(f"{step} exit={completed.returncode}\n{stdout}{stderr}")
        custody_error = {
            UNSAFE_CHECKOUT: "release.worker_checkout_unsafe",
            BUSY_CHECKOUT: "release.worker_checkout_busy",
            DIRTY_CHECKOUT: "release.worker_checkout_dirty",
        }.get(completed.returncode)
        if custody_error is not None:
            if step == "prepare" and evidence_node is not None:
                evidence_node.add_pins(checkout_state="refused")
            raise ProjectReleaseError(
                custody_error,
                f"worker {worker.worker_id!r} checkout custody requires review",
            )
        if completed.returncode:
            raise ProjectReleaseError(
                "release.worker_sync_failed",
                f"worker {worker.worker_id!r} could not {step} its release checkout",
            )
        lines = [line.strip() for line in stdout.splitlines() if line.strip()]
        return lines[-1] if lines else ""

    try:
        known = remote(checkout.prepare(), "prepare")
        if known != revision:
            local_head = _git(root, "rev-parse", "HEAD").stdout.strip()
            if local_head != revision:
                raise ProjectReleaseError(
                    "release.check_dirty", "HEAD moved before worker sync"
                )
            exclusions = (
                (f"^{known}",)
                if re.fullmatch(r"[0-9a-f]{40,64}", known)
                and _git(
                    root, "cat-file", "-e", f"{known}^{{commit}}", check=False
                ).returncode
                == 0
                else ()
            )
            with tempfile.TemporaryDirectory(prefix="litai-release-sync-") as raw:
                bundle = Path(raw) / "sync.bundle"
                _git(root, "bundle", "create", "-q", str(bundle), "HEAD", *exclusions)
                destination = f"{checkout.directory}/{checkout.bundle}"
                if destination.startswith(("~/", "~\\")):
                    destination = destination[2:]
                try:
                    uploaded = RemoteWorkerTransport(worker).upload(
                        bundle,
                        destination,
                        cwd=root,
                        timeout_seconds=timeout,
                        runner=runner,
                    )
                except SshTransportError as exc:
                    raise ProjectReleaseError(
                        "release.worker_sync_failed",
                        f"worker {worker.worker_id!r} rejected the revision bundle",
                    ) from exc
                transcript.append(f"upload exit={uploaded.returncode}")
                if uploaded.returncode:
                    raise ProjectReleaseError(
                        "release.worker_sync_failed",
                        f"worker {worker.worker_id!r} rejected the revision bundle",
                    )
        observed = remote(
            checkout.apply(revision, origin, uploaded=known != revision), "check out"
        )
        if observed != revision:
            raise ProjectReleaseError(
                "release.worker_revision_mismatch",
                f"worker {worker.worker_id!r} release checkout is not at the "
                f"prepared revision {revision}",
            )
    finally:
        if evidence_node is not None:
            evidence_node.attach_text(
                "sync.log",
                _redact_worker_dialog("\n".join(transcript), worker.endpoint),
                role="sync",
            )
    if evidence_node is not None:
        evidence_node.add_pins(checkout_state="reserved")
    return checkout


def _run_release_gate_on_one_worker(
    root: Path,
    policy: ReleasePolicy,
    snapshot: dict[str, object],
    worker: ExecutionWorker,
    *,
    evidence_run: EvidenceRun | None = None,
    evidence_parent: str | None = None,
    argv: tuple[str, ...] | None = None,
    path: str | None = None,
) -> dict[str, object]:
    """Run the declared gate on one POSIX worker; raise on any failure.

    Returns a per-worker record (worker id/endpoint, gate evidence, wall-clock
    duration) so a fan-out caller can aggregate several of these without
    re-running the probe/dispatch sequence per worker.
    """

    assert worker.is_remote and worker.workspace is not None
    argv = policy.gate_argv if argv is None else argv
    context = (
        evidence_run.node(
            path or f"release/target/local/{worker.worker_id}",
            operation="release.target.local.worker",
            parent=evidence_parent,
            host={"kind": "ssh", "worker_id": worker.worker_id},
            pins={
                "worker_id": worker.worker_id,
                **(
                    {"endpoint_digest": _digest_text(worker.endpoint)}
                    if worker.endpoint is not None
                    else {"worker_identity": worker.identity.uri}
                ),
                "workspace": worker.workspace,
            },
        )
        if evidence_run is not None
        else None
    )
    with context if context is not None else nullcontext() as evidence_node:
        runner = BoundedRemoteProcessRunner()
        revision = str(snapshot["head"])
        # Windows OpenSSH workers have no POSIX shell; they run PowerShell.
        windows = worker.requirements.os_family == "windows"
        started = time.monotonic()
        overlay = _remote_live_gate_overlay(root)
        checkout = _sync_worker_checkout(
            root,
            policy,
            worker,
            revision,
            runner,
            windows=windows,
            evidence_node=(
                evidence_node if isinstance(evidence_node, EvidenceNode) else None
            ),
        )
        gate_command = checkout.gate(revision, argv, overlay)
        if isinstance(evidence_node, EvidenceNode):
            evidence_node.add_pins(checkout_state="uncertain")
        try:
            completed = runner.run(
                remote_execute_arguments(
                    worker,
                    gate_command,
                    policy.gate_timeout_seconds,
                    login_shell=not windows,
                ),
                cwd=root,
                timeout_seconds=policy.gate_timeout_seconds,
            )
        except SshTransportError as exc:
            if isinstance(evidence_node, EvidenceNode):
                evidence_node.attach_text(
                    "gate-error.txt",
                    _redact_worker_dialog(exc.message, worker.endpoint),
                    role="gate-error",
                )
            # A gate that started and then hung or flooded its output failed;
            # only a gate that never started leaves the runner unavailable.
            started = exc.code in {
                "execution.ssh_timed_out",
                "execution.ssh_output_too_large",
            }
            raise ProjectReleaseError(
                "release.gate_failed" if started else "release.gate_unavailable",
                f"release gate dispatch to worker {worker.worker_id!r} failed: "
                f"{exc.message}",
            ) from exc
        stdout_text = completed.stdout.decode("utf-8", errors="replace")
        receipt = checkout.terminal_receipt
        released = completed.stderr.endswith(receipt)
        stderr = completed.stderr.removesuffix(receipt)
        stderr_text = stderr.decode("utf-8", errors="replace")
        if isinstance(evidence_node, EvidenceNode):
            evidence_node.attach_text(
                "gate-stdout.log",
                _redact_worker_dialog(stdout_text, worker.endpoint),
                role="stdout",
            )
            evidence_node.attach_text(
                "gate-stderr.log",
                _redact_worker_dialog(stderr_text, worker.endpoint),
                role="stderr",
            )
            evidence_node.add_pins(
                control_envelope_bytes=len(completed.stdout) + len(completed.stderr),
                checkout_state="released" if released else "uncertain",
            )
        if not released:
            raise ProjectReleaseError(
                "release.worker_checkout_uncertain",
                f"worker {worker.worker_id!r} did not confirm the reservation closed",
            )
        duration_ms = round((time.monotonic() - started) * 1000)
        if completed.returncode:
            raise ProjectReleaseError(
                "release.gate_failed",
                f"release gate on worker {worker.worker_id!r} failed with exit "
                f"status {completed.returncode}: "
                + _release_gate_failure_detail(
                    subprocess.CompletedProcess(
                        gate_command, completed.returncode, stdout_text, stderr_text
                    )
                ),
            )
        return {
            "worker_id": worker.worker_id,
            "endpoint": worker.endpoint,
            "duration_ms": duration_ms,
            "evidence_node_id": (
                evidence_node.node_id
                if isinstance(evidence_node, EvidenceNode)
                else None
            ),
            "gate": {
                "argv": list(argv),
                "exit_status": completed.returncode,
                "stdout_digest": _digest_text(stdout_text),
                "stderr_digest": _digest_text(stderr_text),
            },
        }


def _run_release_gate_on_workers(
    root: Path,
    policy: ReleasePolicy,
    snapshot: dict[str, object],
    *,
    evidence_run: EvidenceRun | None = None,
    evidence_parent: str | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    """Fan the declared gate out to every configured POSIX worker in parallel.

    Every dispatched worker must pass; the gate is only as strong as its
    weakest configured machine. Failures are reported deterministically by
    worker id so a flaky rerun always names the same first offender.
    """

    try:
        workers, excluded = _select_release_workers(root)
    except ProjectReleaseError as exc:
        if evidence_run is not None:
            context = evidence_run.node(
                "release/target/local",
                operation="release.target.local",
                parent=evidence_parent,
                pins={"target": "local"},
            )
            with context as unavailable:
                unavailable.mark_unavailable(exc.message)
        raise
    if evidence_run is not None:
        for item in excluded:
            context = evidence_run.node(
                f"release/target/local/{item['worker_id']}",
                operation="release.target.local.worker",
                parent=evidence_parent,
                host={"kind": "ssh", "worker_id": item["worker_id"]},
                pins={
                    "worker_id": item["worker_id"],
                    "endpoint_digest": _digest_text(str(item["endpoint"])),
                },
            )
            with context as evidence_node:
                evidence_node.skip(str(item["reason"]))
    recorder = PerformanceRecorder(
        build_root=_release_perf_build_root(root), project_root=root
    )

    def dispatch(worker: ExecutionWorker) -> dict[str, object]:
        with recorder.span(
            "release.check.worker",
            target_kind="worker",
            target_id=worker.worker_id,
        ):
            return _run_release_gate_on_one_worker(
                root,
                policy,
                snapshot,
                worker,
                evidence_run=evidence_run,
                evidence_parent=evidence_parent,
            )

    outcomes: dict[str, dict[str, object] | ProjectReleaseError] = {}
    with ThreadPoolExecutor(max_workers=len(workers)) as executor:
        future_to_worker = {
            executor.submit(copy_context().run, dispatch, worker): worker
            for worker in workers
        }
        for future in as_completed(future_to_worker):
            worker = future_to_worker[future]
            try:
                outcomes[worker.worker_id] = future.result()
            except ProjectReleaseError as exc:
                outcomes[worker.worker_id] = exc
    failures = {
        worker_id: outcome
        for worker_id, outcome in outcomes.items()
        if isinstance(outcome, ProjectReleaseError)
    }
    if failures:
        first = failures[min(failures)]
        if evidence_run is None:
            raise first
        checkout_states = Counter(
            node.get("pins", {}).get("checkout_state", "unavailable")
            for node in evidence_run.reduced()["nodes"]
            if isinstance(node, dict)
            and node.get("operation") == "release.target.local.worker"
            and node.get("parent_id") == evidence_parent
            and node.get("state") != "skipped"
        )
        summary = ", ".join(
            f"{state}={count}" for state, count in sorted(checkout_states.items())
        )
        raise ProjectReleaseError(
            first.code,
            f"Worker evidence run {evidence_run.run_id} "
            f"records all checkout states ({summary}). {first.message}",
        ) from first
    per_worker = [outcomes[worker.worker_id] for worker in workers]
    gate = {
        "argv": list(policy.gate_argv),
        "exit_status": 0,
        "worker_count": len(per_worker),
    }
    target: dict[str, object] = {
        "kind": "local",
        "workers": per_worker,
        "excluded_workers": list(excluded),
    }
    return gate, target


# Runner failures that mean "this runner cannot provide the platform", so the
# platform falls through to the next tier. A failed action never falls through.
_RUNNER_UNAVAILABLE = frozenset(
    {
        "release.worker_unreachable",
        "release.worker_revision_mismatch",
        "release.worker_sync_failed",
        "release.gate_unavailable",
    }
)


def _host_platform() -> tuple[str | None, str | None] | None:
    """Probe the host running the coding CLI as a worker probe would."""

    from literate_ai.adapters.worker_capabilities import probe_worker_capabilities

    try:
        observed = probe_worker_capabilities(
            ExecutionWorker("release-host", ExecutionWorkerKind.LOCAL)
        )
    except Exception:  # noqa: BLE001 - an unprovable host is simply not a tier
        return None
    return observed.os_family, observed.cpu_architecture


def _qualification_workers(
    root: Path,
) -> tuple[tuple[ExecutionWorker, ...], tuple[dict[str, object], ...]]:
    """Every configured SSH worker, or none when no usable fleet is configured.

    Unlike the POSIX-only ``local`` target, Windows workers take part: the
    planner admits them only for actions that declare a ``windows_argv``.
    """

    try:
        catalog = load_execution_worker_catalog(
            resolve_worker_config_path(project_root=root)
        )
    except (ExecutionDispatchAdapterError, UserAssetPathError):
        return (), ()
    return (
        tuple(
            worker
            for worker in catalog.workers
            if worker.is_remote and worker.workspace is not None
        ),
        (),
    )


def _run_tiered_qualification(
    root: Path,
    policy: ReleasePolicy,
    snapshot: dict[str, object],
    *,
    evidence_run: EvidenceRun | None = None,
    evidence_parent: str | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    """Cover every required platform x action, preferring local, then workers.

    CI runs only when a platform has no left tier or the policy mandates it.
    """

    qualification = policy.qualification
    if _strict_ci_coverage(policy):
        _strict_ci_source(root, policy, snapshot)
    assert qualification is not None
    host = _host_platform()
    workers, excluded = _qualification_workers(root)
    by_id = {worker.worker_id: worker for worker in workers}
    runners = tuple(
        QualificationRunner(
            worker.worker_id,
            worker.requirements.os_family,
            worker.requirements.cpu_architecture,
        )
        for worker in workers
    )
    try:
        plan = plan_qualification(qualification, host=host, workers=runners)
    except ReleaseQualificationError as exc:
        raise ProjectReleaseError(exc.code, str(exc)) from exc
    if plan.workers:
        # Fail before any long host gate when no worker gate could start.
        _remote_live_gate_overlay(root)
    covered: dict[str, dict[str, object]] = {}
    digests: list[str] = []
    runs: list[dict[str, object]] = []

    # One host run covers every required platform the host provides.
    def qualify_locally() -> tuple[list[str], list[dict[str, object]]]:
        assert host is not None
        local_digests: list[str] = []
        local_runs: list[dict[str, object]] = []
        for action in qualification.actions:
            argv = action.argv_for(host[0])
            assert argv is not None
            completed, node_id = _run_release_gate(
                root,
                policy,
                run=evidence_run,
                parent=evidence_parent,
                argv=argv,
                path=f"release/qualification/local/{action.name}",
            )
            if completed.returncode:
                raise ProjectReleaseError(
                    "release.gate_failed",
                    f"{action.name} failed locally with exit status "
                    f"{completed.returncode}: "
                    + _release_gate_failure_detail(completed),
                )
            local_digests.extend(
                (_digest_text(completed.stdout), _digest_text(completed.stderr))
            )
            local_runs.append(
                {
                    "tier": "local",
                    "action": action.name,
                    "argv": list(argv),
                    "evidence_node_id": node_id,
                }
            )
        return local_digests, local_runs

    def qualify_on_workers(platform: str) -> dict[str, object] | None:
        for worker_id in plan.workers.get(platform, ()):
            worker = by_id[worker_id]
            results = []
            try:
                for action in qualification.actions:
                    results.append(
                        _run_release_gate_on_one_worker(
                            root,
                            policy,
                            snapshot,
                            worker,
                            evidence_run=evidence_run,
                            evidence_parent=evidence_parent,
                            argv=action.argv_for(worker.requirements.os_family),
                            path=(
                                f"release/qualification/worker/{worker_id}/"
                                f"{action.name}"
                            ),
                        )
                    )
            except ProjectReleaseError as exc:
                if exc.code in _RUNNER_UNAVAILABLE:
                    continue
                raise
            return {"worker_id": worker_id, "results": results}
        return None

    # The host and every worker platform run concurrently; each is a separate
    # machine, so serializing them only adds wall-clock time. The host gate
    # stays on the calling thread: only the main thread receives
    # KeyboardInterrupt, which is what tears down the host gate's process tree.
    # A failure on any tier still fails the qualification, the host's first:
    # leaving the executor waits for the workers, then re-raises it.
    pending = [
        platform for platform in qualification.platforms if platform not in plan.local
    ]
    with ThreadPoolExecutor(max_workers=max(1, len(pending))) as executor:
        worker_futures = {
            platform: executor.submit(copy_context().run, qualify_on_workers, platform)
            for platform in pending
        }
        if plan.local:
            local_digests, local_runs = qualify_locally()
            digests.extend(local_digests)
            runs.extend(local_runs)
            for platform in plan.local:
                covered[platform] = {"tier": "local"}
    outcomes = {
        platform: future.result() for platform, future in worker_futures.items()
    }
    for platform in pending:
        outcome = outcomes[platform]
        if outcome is None:
            continue
        covered[platform] = {"tier": "worker", "worker_id": outcome["worker_id"]}
        for action, result in zip(
            qualification.actions, outcome["results"], strict=True
        ):
            gate = result["gate"]
            assert isinstance(gate, dict)
            digests.extend((str(gate["stdout_digest"]), str(gate["stderr_digest"])))
            runs.append(
                {
                    "tier": "worker",
                    "action": action.name,
                    "worker_id": outcome["worker_id"],
                    "argv": gate["argv"],
                    "evidence_node_id": result.get("evidence_node_id"),
                }
            )
    remaining = [
        platform for platform in qualification.platforms if platform not in covered
    ]
    ci_required = qualification.ci_mandatory or bool(remaining)
    ci: dict[str, object] | None = None
    if ci_required:
        missing = [item for item in remaining if item not in qualification.ci_platforms]
        if missing:
            raise ProjectReleaseError(
                "release.qualification_incomplete",
                "no available local host, worker or declared CI platform can "
                "provide " + ", ".join(missing),
            )
        _, ci = _run_release_gate_via_github(
            root,
            policy,
            snapshot,
            **(
                {"ci_platforms": tuple(remaining)}
                if _strict_ci_coverage(policy)
                else {}
            ),
        )
        if _strict_ci_coverage(policy):
            ci["coverage"] = ci.pop("ci")["coverage"]
        for platform in remaining:
            covered[platform] = {"tier": "ci", "run_id": ci.get("run_id")}
    try:
        cells = coverage_cells(qualification, covered)
    except ReleaseQualificationError as exc:
        raise ProjectReleaseError(exc.code, str(exc)) from exc
    gate = {
        "argv": list(policy.gate_argv),
        "exit_status": 0,
        # Aggregate of every left-tier run's output digests, in run order.
        "stdout_digest": canonical_identity(digests).uri,
        "stderr_digest": canonical_identity(
            [item["evidence_node_id"] for item in runs]
        ).uri,
    }
    target: dict[str, object] = {
        "kind": "tiered",
        "qualification_identity": qualification.identity,
        "host_platform": None if host is None else list(host),
        "ci_required": ci_required,
        "coverage": cells,
        "runs": runs,
        "excluded_workers": list(excluded),
        "ci": ci,
    }
    return gate, target


def _github_run_matches(
    root: Path,
    repository: str,
    branch: str,
    revision: str,
    workflow: str = "CI",
    *,
    timeout_seconds: float = 60,
) -> list[dict[str, object]]:
    from literate_ai.adapters.github_observation import (
        GitHubObservationError,
        workflow_runs,
    )

    try:
        return workflow_runs(
            root,
            repository,
            branch,
            revision,
            workflow,
            timeout_seconds=timeout_seconds,
            execute=run_bounded_process,
        )
    except GitHubObservationError as exc:
        code = {
            "timeout": "release.gate_timeout",
            "invalid": "release.provider_response_invalid",
            "unavailable": "release.provider_unavailable",
        }[exc.code]
        raise ProjectReleaseError(code, str(exc)) from exc


def _github_run_identity(run: dict[str, object]) -> tuple[object, ...]:
    from literate_ai.adapters.github_observation import run_identity

    return run_identity(run)


def _strict_ci_coverage(policy: ReleasePolicy) -> bool:
    return (
        policy.qualification is not None
        and policy.qualification.ci_coverage is not None
    )


def _require_supported_ci_promotion(policy: ReleasePolicy, operation: str) -> None:
    if _strict_ci_coverage(policy):
        raise ProjectReleaseError(
            "release.ci_coverage_promotion_unsupported",
            "strict CI coverage currently supports qualification/check preparation, "
            f"not {operation}",
        )


def _strict_ci_source(root: Path, policy: ReleasePolicy, snapshot: dict) -> str:
    """Bind committed policy semantics and the actual Git tree, without fetching.

    JSON whitespace/line-ending conversion is not a policy change. Duplicate keys,
    replacement refs, missing objects and hidden policy changes are not accepted.
    """
    from literate_ai.projects import ProjectConfigurationStore

    def git(*arguments):
        return _git(
            root,
            "--no-optional-locks",
            "--no-replace-objects",
            "--no-lazy-fetch",
            *arguments,
        ).stdout

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate policy field")
            result[key] = value
        return result

    try:
        _git_snapshot(root, read_only=True)
        if (
            Path(git("rev-parse", "--show-toplevel").strip()).resolve()
            != root.resolve()
            or git("rev-parse", "HEAD^{commit}").strip() != snapshot["head"]
            or git("symbolic-ref", "--short", "HEAD").strip() != snapshot["branch"]
            or git("status", "--porcelain=v1", "--untracked-files=all").strip()
            or not snapshot["clean"]
        ):
            raise ValueError("source/branch/clean state changed")
        tree = git("rev-parse", f"{snapshot['head']}^{{tree}}").strip()
        paths = [root / RELEASE_POLICY_FILE]
        configuration = ProjectConfigurationStore.discover(root)
        if configuration is not None:
            if configuration.root.resolve() != root.resolve():
                raise ValueError("repository policy belongs to another root")
            paths.append(configuration.manifest_path)
        for path in paths:
            relative = path.relative_to(root).as_posix()
            entry = git("ls-tree", "-z", str(snapshot["head"]), "--", relative)
            if (
                path.is_symlink()
                or path.resolve() != root.resolve() / relative
                or not entry.endswith("\0")
                or entry.count("\0") != 1
                or entry.split(" ", 2)[:2]
                not in (["100644", "blob"], ["100755", "blob"])
            ):
                raise ValueError("policy must be a committed regular file")
            committed = json.loads(
                git("show", f"{snapshot['head']}:{relative}"),
                object_pairs_hook=unique_object,
            )
            current = json.loads(
                path.read_text(encoding="utf-8"), object_pairs_hook=unique_object
            )
            if canonical_identity(committed) != canonical_identity(current):
                raise ValueError("working policy differs from its committed source")
        if load_release_policy(root)[1].identity != policy.identity:
            raise ValueError("effective release policy changed")
        return tree
    except (OSError, ValueError) as exc:
        raise ProjectReleaseError(
            "release.ci_coverage_source_stale",
            "strict CI source/policy cannot be bound to this clean commit",
        ) from exc


def _observe_release_ci_coverage(
    root: Path,
    policy: ReleasePolicy,
    snapshot: dict,
    *,
    platforms: tuple[str, ...],
    deadline: float,
    expected_run: dict | None = None,
) -> dict:
    from literate_ai.adapters.github_observation import GitHubObservationError
    from literate_ai.adapters.release_ci_coverage import observe_ci_coverage
    from literate_ai.release_ci_coverage import CICoverageError

    qualification = policy.qualification
    assert qualification is not None and qualification.ci_coverage is not None
    if policy.provider_kind != "github" or not policy.provider_repository:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "strict CI coverage requires the configured GitHub provider",
        )
    tree = _strict_ci_source(root, policy, snapshot)
    workflow = getattr(_repository_policy(root), "release_ci_workflow", "CI")
    required = {
        (platform, action.name)
        for platform in platforms
        for action in qualification.actions
    }
    try:
        proof = observe_ci_coverage(
            root,
            repository=policy.provider_repository,
            branch=str(snapshot["branch"]),
            revision=str(snapshot["head"]),
            tree=tree,
            policy_identity=policy.identity,
            workflow=workflow,
            qualification=qualification,
            required_cells=required,
            deadline=deadline,
            expected_run=expected_run,
            execute=run_bounded_process,
        )
    except (GitHubObservationError, CICoverageError) as exc:
        raise ProjectReleaseError(f"release.ci_coverage_{exc.code}", str(exc)) from exc
    if (
        _strict_ci_source(root, policy, snapshot) != tree
        or getattr(_repository_policy(root), "release_ci_workflow", "CI") != workflow
    ):
        raise ProjectReleaseError(
            "release.ci_coverage_source_stale",
            "source or workflow policy changed during coverage observation",
        )
    return proof


def _optional_github_success(runs: list[dict[str, object]]) -> dict[str, object] | None:
    """Optional CI cannot hide an unresolved failure behind a pending retry."""
    for run in runs:
        if run["status"] == "completed":
            if run["conclusion"] == "success":
                return run
            if run["conclusion"] not in {"neutral", "skipped"}:
                raise ProjectReleaseError(
                    "release.rc_ci_failed", "an unresolved exact-head GitHub run failed"
                )
        if run["attempt"] > 1:
            raise ProjectReleaseError(
                "release.rc_ci_unavailable",
                "an unfinished or non-successful retry cannot establish "
                "its prior outcome",
            )
    return None


def _run_release_gate_via_github(
    root: Path,
    policy: ReleasePolicy,
    snapshot: dict[str, object],
    *,
    evidence_node: EvidenceNode | None = None,
    ci_platforms: tuple[str, ...] | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    if policy.provider_kind != "github" or not policy.provider_repository:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "the github target requires release_policy.provider.kind == "
            '"github" with a configured repository',
        )
    revision = str(snapshot["head"])
    branch = str(snapshot["branch"])
    workflow = getattr(_repository_policy(root), "release_ci_workflow", "CI")
    deadline = time.monotonic() + policy.gate_timeout_seconds
    run: dict[str, object] | None = None
    observed: dict[str, object] | None = None
    observed_numbers: dict[object, tuple[object, object]] = {}
    while True:
        matches = _github_run_matches(
            root,
            policy.provider_repository,
            branch,
            revision,
            workflow,
            timeout_seconds=max(0, deadline - time.monotonic()),
        )
        selected = matches[0] if matches else None
        for current in matches:
            immutable = (current["workflowDatabaseId"], current["number"])
            if (
                observed_numbers.setdefault(current["databaseId"], immutable)
                != immutable
            ):
                raise ProjectReleaseError(
                    "release.provider_response_invalid",
                    "GitHub changed the workflow or number of an observed run",
                )
        if len(observed_numbers) > 50:
            raise ProjectReleaseError(
                "release.provider_response_invalid",
                "GitHub observation history exceeds the exact-head run bound",
            )
        if observed is not None and (
            selected is None
            or selected["workflowDatabaseId"] != observed["workflowDatabaseId"]
            or (selected["number"], selected["attempt"])
            < (observed["number"], observed["attempt"])
            or (
                selected["number"] == observed["number"]
                and selected["databaseId"] != observed["databaseId"]
            )
        ):
            raise ProjectReleaseError(
                "release.provider_response_invalid",
                "GitHub observation lost or regressed the selected run",
            )
        if selected is not None:
            observed = selected
        if selected is not None and selected["status"] == "completed":
            run = selected
            break
        if time.monotonic() >= deadline:
            raise ProjectReleaseError(
                "release.gate_timeout",
                f"no completed GitHub Actions run for {revision} within "
                f"{policy.gate_timeout_seconds} seconds",
            )
        time.sleep(
            max(0, min(_GITHUB_POLL_INTERVAL_SECONDS, deadline - time.monotonic()))
        )
    conclusion = run.get("conclusion")
    target: dict[str, object] = {
        "kind": "github",
        "run_id": run.get("databaseId"),
        "run_url": run.get("url"),
        "conclusion": conclusion,
        "repository": policy.provider_repository,
        "workflow_id": run["workflowDatabaseId"],
        "run_number": run["number"],
        "attempt": run["attempt"],
        "revision": revision,
        "branch": branch,
        "policy_identity": policy.identity,
    }
    if conclusion != "success":
        if evidence_node is not None:
            run_id = run.get("databaseId")
            try:
                if run_id is None:
                    raise ValueError("GitHub run omitted databaseId")
                failed_jobs = subprocess.run(
                    ("gh", "run", "view", str(run_id), "--log-failed"),
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=max(1, int(deadline - time.monotonic())),
                )
                if failed_jobs.returncode:
                    raise RuntimeError(
                        (failed_jobs.stderr or failed_jobs.stdout).strip()
                        or f"gh exited with status {failed_jobs.returncode}"
                    )
                output = failed_jobs.stdout
                limit = 256 * 1024
                if len(output.encode("utf-8")) > 2 * limit:
                    encoded = output.encode("utf-8")
                    output = (
                        encoded[:limit].decode("utf-8", errors="replace")
                        + "\n...[failed-job log elided]...\n"
                        + encoded[-limit:].decode("utf-8", errors="replace")
                    )
                evidence_node.attach_text(
                    "failed-jobs.log",
                    output,
                    role="failed-jobs",
                    media_type="text/plain",
                )
            except Exception as exc:
                evidence_node.add_pins(
                    failed_jobs_log_unavailable=type(exc).__name__ + ": " + str(exc)
                )
        raise ProjectReleaseError(
            "release.gate_failed",
            f"GitHub Actions run {run.get('url')} concluded {conclusion!r}",
        )
    gate = {
        "argv": list(policy.gate_argv),
        "exit_status": 0,
        "stdout_digest": _digest_text(json.dumps(run, sort_keys=True)),
        "stderr_digest": _digest_text(""),
    }
    if _strict_ci_coverage(policy):
        qualification = policy.qualification
        assert qualification is not None
        platforms = qualification.platforms if ci_platforms is None else ci_platforms
        if qualification.ci_mandatory:
            platforms = tuple(dict.fromkeys((*platforms, *qualification.ci_platforms)))
        target["ci"] = {
            "coverage": _observe_release_ci_coverage(
                root,
                policy,
                snapshot,
                platforms=platforms,
                deadline=deadline,
                expected_run=run,
            )
        }
    return gate, target


def _close_release_ci_coverage(
    root: Path, policy: ReleasePolicy, snapshot: dict, target: dict
) -> None:
    if not _strict_ci_coverage(policy):
        return
    qualification = policy.qualification
    assert qualification is not None
    _strict_ci_source(root, policy, snapshot)
    ci = target.get("ci")
    if ci is None:
        if qualification.ci_mandatory or any(
            cell.get("tier") == "ci" for cell in target.get("coverage", [])
        ):
            raise ProjectReleaseError(
                "release.ci_coverage_incomplete", "strict CI proof is required"
            )
        return
    if not isinstance(ci, dict) or not isinstance(ci.get("coverage"), dict):
        raise ProjectReleaseError(
            "release.ci_coverage_incomplete", "strict CI proof is missing"
        )
    platforms = (
        qualification.platforms
        if target.get("kind") == "github"
        else tuple(
            dict.fromkeys(
                cell["platform"]
                for cell in target.get("coverage", [])
                if cell["tier"] == "ci"
            )
        )
    )
    if qualification.ci_mandatory:
        platforms = tuple(dict.fromkeys((*platforms, *qualification.ci_platforms)))
    current = _observe_release_ci_coverage(
        root,
        policy,
        snapshot,
        platforms=platforms,
        deadline=time.monotonic() + min(300, policy.gate_timeout_seconds),
    )
    if current["identity"] != ci["coverage"].get("identity"):
        raise ProjectReleaseError(
            "release.ci_coverage_stale",
            "CI proof changed before recording qualification",
        )


def _release_record_destination(root: Path, output: Path) -> Path:
    destination = output if output.is_absolute() else root / output
    try:
        resolved_root = root.resolve(strict=True)
        resolved_parent = destination.parent.resolve(strict=False)
    except OSError as exc:
        raise ProjectReleaseError(
            "release.record_unavailable", "prepared-record parent is unavailable"
        ) from exc
    inside = (
        resolved_parent == resolved_root or resolved_root in resolved_parent.parents
    )
    if inside:
        relative = destination.relative_to(root)
        if not relative.parts or (
            relative.parts[0] != "_build" and relative.parts[:2] != ("litai", "_build")
        ):
            raise ProjectReleaseError(
                "release.record_overlaps_authority",
                "a project-local prepared record must be written beneath _build",
            )
    if destination.is_symlink():
        raise ProjectReleaseError(
            "release.record_unsafe", "prepared-record destination cannot be a symlink"
        )
    return destination


def _check_release(
    project: Path,
    plan_path: Path,
    *,
    output: Path,
    target: str | None = None,
    evidence_run: EvidenceRun | None = None,
    evidence_node: EvidenceNode | None = None,
    actor: str | None = None,
    break_glass_reason: str | None = None,
) -> dict[str, object]:
    plan = _load_record(plan_path, RELEASE_PLAN_SCHEMA)
    if plan.get("dry_run") is True:
        raise ProjectReleaseError(
            "release.plan_dry_run_forbidden",
            "cannot check a dry-run release plan; generate a live plan first",
        )
    root, policy = load_release_policy(project)
    _require_release_placement(root, policy, plan)
    _require_semver_release(policy)
    authorization: dict[str, str | None] | None = None
    if policy.schema == RELEASE_POLICY_SCHEMA:
        _require_pre_release_target(root, policy, str(plan["next_version"]))
        authorization = _authorize(
            root,
            policy,
            actor=actor,
            operation="release check",
            allow_break_glass=plan["transition"] == "patch",
            break_glass_reason=break_glass_reason,
        )
    snapshot = _git_snapshot(
        root, **({"read_only": True} if _strict_ci_coverage(policy) else {})
    )
    if evidence_node is not None:
        evidence_node.add_pins(
            plan_identity=plan.get("identity"),
            policy_identity=policy.identity,
            base_revision=plan.get("source_revision"),
            prepared_revision=snapshot.get("head"),
            branch=snapshot.get("branch"),
            version=plan.get("next_version"),
            tag=plan.get("tag"),
            provider=plan.get("provider"),
        )
    if not snapshot["clean"]:
        raise ProjectReleaseError(
            "release.check_dirty", "release check requires a clean prepared commit"
        )
    if snapshot["branch"] != _plan_cut_branch(plan):
        raise ProjectReleaseError(
            "release.plan_stale", "prepared release is on a different branch"
        )
    _require_release_line(
        policy,
        branch=str(snapshot["branch"]),
        version=str(plan["next_version"]),
    )
    ancestor = _git(
        root,
        "merge-base",
        "--is-ancestor",
        str(plan["source_revision"]),
        str(snapshot["head"]),
        check=False,
    )
    if ancestor.returncode:
        raise ProjectReleaseError(
            "release.plan_stale", "prepared commit does not descend from the plan"
        )
    changed = frozenset(
        _git(
            root,
            "diff",
            "--name-only",
            f"{plan['source_revision']}..{snapshot['head']}",
        ).stdout.splitlines()
    )
    # The configured test receipt necessarily binds to the exact prepared
    # revision (it hashes the full project authority graph), so refreshing
    # it is only possible *after* prepare's own commit -- exclude it from
    # the scope check rather than forcing every project with a receipt
    # policy into an unsatisfiable prepare-then-freeze sequence.
    project = discover_project(root)
    definition = getattr(project, "definition", None)
    test_receipt_path = getattr(definition, "test_receipt", None)
    reviewed_documentation_path = (
        None
        if policy.documentation_authority_paths
        else _reviewed_documentation_authority_path(root)
    )
    declared = frozenset(
        {
            policy.changelog_path,
            *_version_binding_paths(root, policy),
            *policy.documentation_authority_paths,
            *((reviewed_documentation_path,) if reviewed_documentation_path else ()),
            *((test_receipt_path,) if test_receipt_path else ()),
        }
    )
    recovering_current_version = (
        not changed
        and plan["transition"] == "explicit"
        and plan["current_version"] == plan["next_version"]
        and _changelog_version_heading_count(
            _binding_path(root, policy.changelog_path).read_text(encoding="utf-8"),
            plan["next_version"],
        )
        == 1
    )
    if (not changed and not recovering_current_version) or not changed <= declared:
        raise ProjectReleaseError(
            "release.prepared_scope_invalid",
            "prepared commit must change only declared release authority paths",
        )
    if policy.identity != plan["policy_identity"]:
        raise ProjectReleaseError(
            "release.plan_stale", "release policy changed after planning"
        )
    version = current_release_version(root, policy)
    if version != plan["next_version"]:
        raise ProjectReleaseError(
            "release.not_prepared", "declared versions do not equal the planned version"
        )
    contributions = _revalidate_release_closure(
        root,
        policy,
        plan,
        revision=str(snapshot["head"]),
        require_default_branch_ancestry=True,
    )
    tags = _git(root, "tag", "--list", str(plan["tag"])).stdout.splitlines()
    if tags:
        raise ProjectReleaseError(
            "release.tag_exists", f"release tag already exists: {plan['tag']}"
        )
    # A declared platform x action qualification is satisfied left to right
    # (host, workers, CI) unless the caller explicitly selects one target.
    resolved_target = (
        "tiered"
        if target is None and policy.qualification is not None
        else _resolve_release_target(root, target)
    )
    if _strict_ci_coverage(policy) and resolved_target not in {"tiered", "github"}:
        raise ProjectReleaseError(
            "release.ci_coverage_target_unsupported",
            "strict CI coverage requires tiered or explicit GitHub qualification",
        )
    if evidence_node is not None:
        evidence_node.add_pins(resolved_target=resolved_target)
    if resolved_target == "tiered" and policy.qualification is None:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "the tiered target requires release_policy.qualification",
        )
    if resolved_target == "gitlab":
        raise ProjectReleaseError(
            "release.target_unsupported",
            "the gitlab release-gate target is not yet supported; use "
            "--target local or --target github",
        )
    if resolved_target == "tiered":
        gate, target_evidence = _run_tiered_qualification(
            root,
            policy,
            snapshot,
            evidence_run=evidence_run,
            evidence_parent=evidence_node.node_id if evidence_node else None,
        )
    elif resolved_target == "local":
        gate, target_evidence = _run_release_gate_on_workers(
            root,
            policy,
            snapshot,
            evidence_run=evidence_run,
            evidence_parent=evidence_node.node_id if evidence_node else None,
        )
    elif resolved_target == "github":
        target_context = (
            evidence_run.node(
                "release/target/github",
                operation="release.target.github",
                parent=evidence_node.node_id if evidence_node else None,
                pins={"revision": snapshot["head"], "branch": snapshot["branch"]},
            )
            if evidence_run is not None
            else None
        )
        with (
            target_context if target_context is not None else nullcontext()
        ) as target_node:
            try:
                gate, target_evidence = _run_release_gate_via_github(
                    root, policy, snapshot, evidence_node=target_node
                )
                if isinstance(target_node, EvidenceNode):
                    target_node.add_pins(
                        run_id=target_evidence.get("run_id"),
                        run_url=target_evidence.get("run_url"),
                        conclusion=target_evidence.get("conclusion"),
                    )
            except ProjectReleaseError as exc:
                if isinstance(target_node, EvidenceNode):
                    target_node.add_pins(error_code=exc.code)
                raise
    else:
        # No explicit --target and no declared ci_targets preference: preserve
        # today's existing behavior of running the gate directly on whatever
        # machine invoked `litai release check`.
        if evidence_run is not None and evidence_node is not None:
            for skipped_target, reason in (
                ("local", "not requested; no SSH worker fan-out is needed"),
                ("github", "not requested; no GitHub provider fan-out is needed"),
            ):
                context = evidence_run.node(
                    f"release/target/{skipped_target}",
                    operation=f"release.target.{skipped_target}",
                    parent=evidence_node.node_id,
                    pins={"target": skipped_target},
                )
                with context as skipped_node:
                    skipped_node.skip(reason)
        completed, gate_node_id = _run_release_gate(
            root,
            policy,
            run=evidence_run,
            parent=evidence_node.node_id if evidence_node else None,
        )
        if completed.returncode:
            # The gate is the longest step in a release. Reporting only its
            # exit status forces the operator to re-run a multi-hour command
            # by hand to learn what failed, so carry a bounded tail of what
            # it actually said.
            raise ProjectReleaseError(
                "release.gate_failed",
                f"release gate failed with exit status {completed.returncode}: "
                + _release_gate_failure_detail(completed),
            )
        gate = {
            "argv": list(policy.gate_argv),
            "exit_status": completed.returncode,
            "stdout_digest": _digest_text(completed.stdout),
            "stderr_digest": _digest_text(completed.stderr),
        }
        if isinstance(gate_node_id, str):
            gate["evidence_node_id"] = gate_node_id
            gate["stdout_path"] = f"{gate_node_id}/stdout.log"
            gate["stderr_path"] = f"{gate_node_id}/stderr.log"
        target_evidence = {"kind": "legacy-local"}
    artifact_context = (
        evidence_run.node(
            "release/artifacts",
            operation="release.artifacts",
            parent=evidence_node.node_id if evidence_node else None,
            pins={"revision": snapshot["head"], "version": version},
        )
        if evidence_run is not None and policy.artifact_gate is not None
        else nullcontext()
    )
    with artifact_context:
        artifacts = _qualify_release_files(root, policy, snapshot, version)
    receipt_context = (
        evidence_run.node(
            "release/receipt",
            operation="release.receipt",
            parent=evidence_node.node_id if evidence_node else None,
            pins={"revision": snapshot["head"]},
        )
        if evidence_run is not None
        else nullcontext()
    )
    with receipt_context:
        authenticated_receipt = _require_authenticated_release_receipt(root, policy)
    _close_release_ci_coverage(root, policy, snapshot, target_evidence)
    result: dict[str, object] = {
        "schema": LEGACY_PREPARED_RELEASE_SCHEMA,
        "plan_identity": plan["identity"],
        "policy_identity": policy.identity,
        "base_revision": plan["source_revision"],
        "prepared_revision": snapshot["head"],
        "branch": snapshot["branch"],
        "version": version,
        "tag": plan["tag"],
        "transition": plan["transition"],
        "release_class": plan.get("release_class"),
        "stable_predecessor": plan.get("stable_predecessor"),
        "remote": policy.remote,
        "provider": plan["provider"],
        "gate": gate,
        "target": target_evidence,
        "collateral": plan.get("collateral", []),
        **({"artifacts": artifacts} if artifacts is not None else {}),
        **(
            {"authenticated_receipt_identity": authenticated_receipt}
            if authenticated_receipt is not None
            else {}
        ),
    }
    if contributions is not None:
        result["contributions"] = contributions
    if authorization is not None:
        result["authorization"] = authorization
    if evidence_run is not None and evidence_node is not None:
        result["evidence"] = {
            "run_id": evidence_run.run_id,
            "root": str(evidence_run.root.resolve()),
            "index_path": str(evidence_run.root / "index.json"),
            "node_id": evidence_node.node_id,
        }
        result["schema"] = PREPARED_RELEASE_SCHEMA
    if "authority_placement_identity" in plan:
        _require_release_placement(root, policy, plan)
        result["authority_placement_identity"] = plan["authority_placement_identity"]
    result["identity"] = canonical_identity(result).uri
    destination = _release_record_destination(root, output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        destination,
        json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n",
    )
    return {**result, "record": str(destination)}


@_strict_ci_observation
def check_release(
    project: Path,
    plan_path: Path,
    *,
    output: Path,
    target: str | None = None,
    actor: str | None = None,
    break_glass_reason: str | None = None,
) -> dict[str, object]:
    """Check one prepared release while retaining a fail-soft evidence closure."""

    selected = discover_project(project.resolve(strict=True))
    if selected is not None and selected.definition.framework_directory is not None:
        root, policy = load_release_policy(project)
        _require_release_placement(
            root, policy, _load_record(plan_path, RELEASE_PLAN_SCHEMA)
        )
    run = attach_run(project)
    if run is None:
        run = open_run(project, operation="release.check")
    if run is not None:
        report_progress(f"Release evidence root: {run.root}")
    state = "failed"
    result: dict[str, Any] = {}
    context = (
        run.node("release", operation="release.check")
        if run is not None
        else nullcontext()
    )
    try:
        with context as evidence_node:
            try:
                result = _check_release(
                    project,
                    plan_path,
                    output=output,
                    target=target,
                    evidence_run=run,
                    evidence_node=(
                        evidence_node
                        if isinstance(evidence_node, EvidenceNode)
                        else None
                    ),
                    actor=actor,
                    break_glass_reason=break_glass_reason,
                )
                state = "passed"
                return result
            except ProjectReleaseError as exc:
                if isinstance(evidence_node, EvidenceNode):
                    evidence_node.add_pins(error_code=exc.code)
                raise
            except BaseException as exc:
                if isinstance(evidence_node, EvidenceNode):
                    evidence_node.add_pins(
                        error_code=f"exception.{type(exc).__name__.casefold()}"
                    )
                raise
    finally:
        if run is not None:
            run.close(state)
            if selected is not None:
                # The release result and evidence are already finalized. Failure
                # to read timing or write operator state cannot change either.
                with suppress(Exception):
                    from literate_ai.evidence_timing import summarize_timing

                    target_kind = result.get("target", {}).get("kind", target)
                    topology = {
                        "legacy-local": "local",
                        "local": "remote-worker",
                        "github": "ci-hosted",
                    }.get(target_kind, "mixed")
                    PerformanceRecorder(
                        build_root=_release_perf_build_root(selected.root),
                        project_root=selected.root,
                        project_id=selected.definition.project_id,
                        run_id=run.run_id,
                    ).record_to_ledger(
                        operation_class="release-check",
                        evidence_timing_summary=summarize_timing(run.reduced()),
                        execution_topology=topology,
                        terminal_state=state,
                        git_commit=result.get("prepared_revision"),
                        release_version=result.get("version"),
                    )


@_strict_ci_observation
def qualify_release(project: Path, *, output: Path) -> dict[str, object]:
    """Cover the policy's platform x action matrix at the exact clean HEAD.

    The record lets RC tagging and release-line merges accept left-tier
    (host and worker) results in place of CI when CI is not required.
    """

    root, policy = load_release_policy(project)
    if policy.qualification is None:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "release qualification requires release_policy.qualification",
        )
    snapshot = _git_snapshot(
        root, **({"read_only": True} if _strict_ci_coverage(policy) else {})
    )
    if not snapshot["clean"]:
        raise ProjectReleaseError(
            "release.check_dirty", "release qualification requires a clean commit"
        )
    gate, target = _run_tiered_qualification(root, policy, snapshot)
    if (
        _git_snapshot(
            root, **({"read_only": True} if _strict_ci_coverage(policy) else {})
        )["head"]
        != snapshot["head"]
    ):
        raise ProjectReleaseError(
            "release.qualification_stale", "HEAD moved during qualification"
        )
    _close_release_ci_coverage(root, policy, snapshot, target)
    record: dict[str, object] = {
        "schema": QUALIFICATION_RECORD_SCHEMA,
        "revision": snapshot["head"],
        "branch": snapshot["branch"],
        "policy_identity": policy.qualification.identity,
        "gate": gate,
        **{key: value for key, value in target.items() if key != "kind"},
    }
    record["identity"] = canonical_identity(record).uri
    if _strict_ci_coverage(policy):
        try:
            require_qualification_record(
                record,
                policy.qualification,
                revision=str(snapshot["head"]),
                release_policy_identity=policy.identity,
            )
        except ReleaseQualificationError as exc:
            raise ProjectReleaseError(exc.code, str(exc)) from exc
    destination = _release_record_destination(root, output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        destination,
        json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n",
    )
    return {**record, "record": str(destination)}


def _left_tier_qualification(
    root: Path,
    policy: ReleasePolicy,
    qualification: Path | None,
    *,
    revision: str,
) -> dict[str, object] | None:
    """Return an exact-revision record that makes CI optional, if one applies."""

    if qualification is None:
        return None
    if policy.qualification is None:
        raise ProjectReleaseError(
            "release.target_unconfigured",
            "a qualification record requires release_policy.qualification",
        )
    try:
        record = json.loads(Path(qualification).read_text(encoding="utf-8"))
        require_qualification_record(
            record,
            policy.qualification,
            revision=revision,
            release_policy_identity=policy.identity,
        )
    except (OSError, ValueError) as exc:
        if isinstance(exc, ReleaseQualificationError):
            raise ProjectReleaseError(exc.code, str(exc)) from exc
        raise ProjectReleaseError(
            "release.qualification_invalid", "cannot read the qualification record"
        ) from exc
    # Whether CI is required is derived from the policy and the coverage cells,
    # never taken from the record's own flag. The record is local evidence that
    # anyone able to write this checkout could also forge; it waives only
    # optional CI, and completed failing CI still blocks.
    ci_required = (
        record.get("ci_required") is not False
        or policy.qualification.ci_mandatory
        or any(
            isinstance(cell, dict) and cell.get("tier") == "ci"
            for cell in record["coverage"]
        )
    )
    return None if ci_required else record


def create_release_candidate(
    project: Path,
    *,
    version: str,
    actor: str | None,
    authorize_external_write: bool,
    qualification: Path | None = None,
) -> dict[str, object]:
    if not authorize_external_write:
        raise ProjectReleaseError(
            "release.external_authorization_required",
            "rc requires --authorize-external-write",
        )
    root, policy = load_release_policy(project)
    _require_supported_ci_promotion(policy, "RC publication")
    _require_semver_release(policy)
    authorization = _authorize(
        root, policy, actor=actor, operation="release candidate publication"
    )
    canonical = _canonical_version(version, policy.version_scheme)
    syntax = (
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\."
        r"(?:0|[1-9][0-9]*)-rc\.[1-9][0-9]*"
    )
    if not _is_prerelease(canonical, policy.version_scheme) or not re.fullmatch(
        syntax, canonical
    ):
        raise ProjectReleaseError(
            "release.rc_version_invalid",
            "RC version must be canonical x.y.z-rc.N (semver)",
        )
    _require_pre_release_target(root, policy, canonical)
    snapshot = _git_snapshot(root)
    if not snapshot["clean"] or snapshot["branch"] != policy.default_branch:
        raise ProjectReleaseError(
            "release.rc_source_invalid",
            "RC tagging requires a clean default-branch checkout",
        )
    if policy.provider_kind != "github" or not policy.provider_repository:
        raise ProjectReleaseError(
            "release.target_unconfigured", "RC tagging requires a GitHub provider"
        )
    left_tiers = _left_tier_qualification(
        root, policy, qualification, revision=str(snapshot["head"])
    )
    deadline = time.monotonic() + policy.gate_timeout_seconds
    workflow = getattr(_repository_policy(root), "release_ci_workflow", "CI")

    def selected_ci():
        matches = _github_run_matches(
            root,
            policy.provider_repository,
            str(snapshot["branch"]),
            str(snapshot["head"]),
            workflow,
            timeout_seconds=max(0, deadline - time.monotonic()),
        )
        if left_tiers is not None:
            return _optional_github_success(matches)
        selected = matches[0] if matches else None
        if selected is None or selected["status"] != "completed":
            raise ProjectReleaseError(
                "release.rc_ci_unavailable",
                "RC tagging requires successful current exact-head GitHub CI, "
                "or complete host/worker qualification when CI is optional",
            )
        if selected["conclusion"] != "success":
            raise ProjectReleaseError(
                "release.rc_ci_failed",
                "the current exact-head GitHub run did not succeed",
            )
        return selected

    green = selected_ci()
    tag = f"{policy.tag_prefix}{canonical}"
    if _local_tag_revision(root, tag) is not None:
        raise ProjectReleaseError(
            "release.tag_exists", f"release tag already exists: {tag}"
        )
    remote_tag, _annotated = _remote_tag_revision(root, policy.remote, tag)
    if remote_tag is not None:
        raise ProjectReleaseError(
            "release.tag_exists", f"release tag already exists: {tag}"
        )
    fresh_ci = selected_ci()
    if (None if green is None else _github_run_identity(green)) != (
        None if fresh_ci is None else _github_run_identity(fresh_ci)
    ):
        raise ProjectReleaseError(
            "release.rc_ci_changed", "CI run or attempt changed before RC tagging"
        )
    fresh_root, fresh_policy = load_release_policy(root)
    fresh_snapshot = _git_snapshot(root)
    if (
        fresh_root != root
        or fresh_policy.identity != policy.identity
        or not fresh_snapshot["clean"]
        or fresh_snapshot["head"] != snapshot["head"]
        or fresh_snapshot["branch"] != snapshot["branch"]
        or getattr(_repository_policy(root), "release_ci_workflow", "CI") != workflow
    ):
        raise ProjectReleaseError(
            "release.rc_source_changed",
            "RC source or policy changed during CI observation",
        )
    _git(
        root,
        "tag",
        "-s" if policy.signed_tag else "-a",
        tag,
        "-m",
        f"Release candidate {tag}",
        str(snapshot["head"]),
    )
    _git(root, "push", policy.remote, f"refs/tags/{tag}")
    # Build wheel and create a prerelease GitHub Release with the asset
    wheel_path: Path | None = None
    if policy.provider_kind == "github" and policy.provider_repository:
        wheel_path = _build_wheel(root)
        try:
            create_args = [
                "gh",
                "release",
                "create",
                tag,
                "--repo",
                policy.provider_repository,
                "--title",
                f"Release {tag}",
                "--generate-notes",
                "--prerelease",
            ]
            subprocess.run(
                create_args,
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except (
            OSError,
            subprocess.TimeoutExpired,
            subprocess.CalledProcessError,
        ) as exc:
            raise ProjectReleaseError(
                "release.provider_unavailable",
                f"GitHub Release creation failed: {exc}",
            ) from exc
        if wheel_path is not None:
            _upload_wheel_asset(root, policy.provider_repository, tag, wheel_path)
    return {
        "schema": "literate-ai/release-candidate-receipt@1",
        "version": canonical,
        "tag": tag,
        "revision": snapshot["head"],
        "remote": policy.remote,
        "ci": None
        if green is None
        else {
            "run_id": green.get("databaseId"),
            "run_url": green.get("url"),
            "conclusion": "success",
            "repository": policy.provider_repository,
            "workflow_id": green["workflowDatabaseId"],
            "run_number": green["number"],
            "attempt": green["attempt"],
            "revision": snapshot["head"],
            "policy_identity": policy.identity,
        },
        **(
            {"qualification_identity": left_tiers["identity"]}
            if left_tiers is not None
            else {}
        ),
        "authorization": authorization,
        "wheel": str(wheel_path) if wheel_path is not None else None,
    }


def _local_tag_revision(root: Path, tag: str) -> str | None:
    completed = _git(
        root, "rev-parse", "--verify", f"refs/tags/{tag}^{{}}", check=False
    )
    return completed.stdout.strip() if completed.returncode == 0 else None


def _require_local_tag_shape(root: Path, tag: str, *, signed: bool) -> None:
    object_type = _git(root, "cat-file", "-t", f"refs/tags/{tag}").stdout.strip()
    if object_type != "tag":
        raise ProjectReleaseError(
            "release.local_tag_invalid", f"release tag is not annotated: {tag}"
        )
    if signed:
        verified = _git(root, "tag", "-v", tag, check=False)
        if verified.returncode:
            raise ProjectReleaseError(
                "release.local_tag_invalid",
                f"release tag does not have a locally verifiable signature: {tag}",
            )


def _remote_tag_revision(root: Path, remote: str, tag: str) -> tuple[str | None, bool]:
    completed = _git(
        root,
        "ls-remote",
        "--tags",
        remote,
        f"refs/tags/{tag}",
        f"refs/tags/{tag}^{{}}",
        check=False,
    )
    if completed.returncode:
        raise ProjectReleaseError(
            "release.remote_unavailable", f"cannot inspect remote {remote!r}"
        )
    refs = {
        reference: revision
        for line in completed.stdout.splitlines()
        if "\t" in line
        for revision, reference in (line.split("\t", 1),)
    }
    peeled = refs.get(f"refs/tags/{tag}^{{}}")
    direct = refs.get(f"refs/tags/{tag}")
    return peeled or direct, peeled is not None


def _remote_branch_revision(root: Path, remote: str, branch: str) -> str | None:
    completed = _git(
        root,
        "ls-remote",
        "--heads",
        remote,
        f"refs/heads/{branch}",
        check=False,
    )
    if completed.returncode:
        raise ProjectReleaseError(
            "release.remote_unavailable", f"cannot inspect remote {remote!r}"
        )
    line = completed.stdout.strip()
    return line.split("\t", 1)[0] if "\t" in line else None


def merge_release_pull_request(
    project: Path,
    *,
    number: int,
    actor: str | None,
    authorize_external_write: bool,
    qualification: Path | None = None,
) -> dict[str, object]:
    if not authorize_external_write:
        raise ProjectReleaseError(
            "release.external_authorization_required",
            "release-line PR merge requires --authorize-external-write",
        )
    root, policy = load_release_policy(project)
    _require_supported_ci_promotion(policy, "release-line merge")
    _require_semver_release(policy)
    if policy.provider_kind != "github" or not policy.provider_repository:
        raise ProjectReleaseError(
            "release.target_unconfigured", "release-line PR merge requires GitHub"
        )
    authorization = _authorize(
        root, policy, actor=actor, operation="release-line pull request merge"
    )
    try:
        completed = subprocess.run(
            (
                "gh",
                "pr",
                "view",
                str(number),
                "--repo",
                policy.provider_repository,
                "--json",
                "number,state,isDraft,baseRefName,headRefOid,body,statusCheckRollup",
            ),
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        metadata = json.loads(completed.stdout) if completed.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        raise ProjectReleaseError(
            "release.provider_unavailable",
            "cannot inspect immutable GitHub PR metadata",
        ) from exc
    if not isinstance(metadata, dict):
        raise ProjectReleaseError(
            "release.provider_unavailable",
            "cannot inspect immutable GitHub PR metadata",
        )
    base = metadata.get("baseRefName")
    if not isinstance(base, str) or not _RELEASE_LINE.fullmatch(base):
        raise ProjectReleaseError(
            "release.pr_base_invalid",
            "release merge command only accepts release-line PRs",
        )
    body = metadata.get("body")
    trailer = f"Release-Line: {base}"
    if not isinstance(body, str) or trailer not in body.splitlines():
        raise ProjectReleaseError(
            "release.pr_trailer_invalid",
            f"PR body must contain exact trailer {trailer!r}",
        )
    checks = metadata.get("statusCheckRollup")
    if metadata.get("state") != "OPEN" or metadata.get("isDraft") is not False:
        raise ProjectReleaseError(
            "release.pr_not_mergeable", "PR must be open and non-draft"
        )
    head = metadata.get("headRefOid")
    if not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40,64}", head):
        raise ProjectReleaseError(
            "release.provider_response_invalid", "PR head is invalid"
        )
    left_tiers = _left_tier_qualification(root, policy, qualification, revision=head)
    if not isinstance(checks, list) or any(
        not isinstance(check, dict) for check in checks
    ):
        raise ProjectReleaseError(
            "release.provider_response_invalid", "PR checks are invalid"
        )
    if left_tiers is not None:
        # CI is optional here, but a check that completed and failed is still
        # evidence against this head; only pending or absent checks are waived.
        if any(
            check.get("conclusion") not in {None, "", "SUCCESS", "NEUTRAL", "SKIPPED"}
            for check in checks
        ):
            raise ProjectReleaseError(
                "release.pr_checks_not_green", "a release-line PR check failed"
            )
    elif not checks or any(
        check.get("conclusion") not in {"SUCCESS", "NEUTRAL", "SKIPPED"}
        for check in checks
    ):
        raise ProjectReleaseError(
            "release.pr_checks_not_green", "all release-line PR checks must be green"
        )
    method = getattr(
        getattr(_repository_policy(root), "merge_method", None), "value", "merge"
    )
    merged = subprocess.run(
        (
            "gh",
            "pr",
            "merge",
            str(number),
            "--repo",
            policy.provider_repository,
            f"--{method}",
            "--match-head-commit",
            head,
        ),
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if merged.returncode:
        raise ProjectReleaseError(
            "release.pr_merge_failed", "GitHub rejected the guarded release-line merge"
        )
    return {
        "schema": "literate-ai/release-line-merge-receipt@1",
        "pull_request": number,
        "base": base,
        "head_revision": head,
        "merge_method": method,
        **(
            {"qualification_identity": left_tiers["identity"]}
            if left_tiers is not None
            else {}
        ),
        "authorization": authorization,
    }


def _changelog_release_notes(text: str, version: str) -> str:
    """Extract just one version's section from a changelog for release notes.

    `prepare_release` inserts each new version's heading directly under the
    permanent `## Unreleased` placeholder (never renaming it), so the raw
    changelog file always starts with "## Unreleased" followed by every past
    version too. Publishing that whole file as GitHub release notes made
    v0.5.0's release page open with the word "Unreleased" instead of its own
    entries -- this isolates one version's own text instead.
    """
    lines = text.splitlines(keepends=True)
    heading = re.compile(rf"^## {re.escape(version)}(?:\s|$)")
    start = next(
        (index for index, line in enumerate(lines) if heading.match(line)), None
    )
    if start is None:
        raise ProjectReleaseError(
            "release.changelog_invalid",
            f"changelog has no heading for version {version}",
        )
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if lines[index].startswith("## ")
        ),
        len(lines),
    )
    return "".join(lines[start + 1 : end]).strip("\n") + "\n"


def _qualified_release_files(
    root: Path,
    policy: ReleasePolicy,
    prepared: dict[str, Any],
    *,
    check_bytes: bool = True,
) -> dict[str, Any] | None:
    from literate_ai.release_files import validate_release_files

    if policy.artifact_gate is None:
        if "artifacts" in prepared:
            raise ProjectReleaseError(
                "release.artifacts_invalid",
                "artifact evidence requires its original policy",
            )
        return None
    try:
        return validate_release_files(
            root,
            prepared.get("artifacts"),
            revision=str(prepared["prepared_revision"]),
            version=str(prepared["version"]),
            required_roles=tuple(policy.artifact_gate["required_roles"]),
            check_bytes=check_bytes,
        )
    except (ValueError, OSError) as exc:
        raise ProjectReleaseError("release.artifacts_invalid", str(exc)) from exc


def _qualify_release_files(
    root: Path,
    policy: ReleasePolicy,
    snapshot: dict[str, Any],
    version: str,
) -> dict[str, Any] | None:
    from literate_ai.release_files import release_file_path

    gate = policy.artifact_gate
    if gate is None:
        return None
    try:
        destination = release_file_path(root, gate["manifest"])
        _release_record_destination(root, destination)
        # A successful command must create fresh evidence, never reuse an old pass.
        if destination.exists():
            destination.unlink()
        subprocess.run(
            gate["argv"],
            cwd=root,
            env=_gate_environment(),
            check=True,
            timeout=gate["timeout_seconds"],
        )
        artifacts = _read_json(destination, code="release.artifacts_invalid")
        result = _qualified_release_files(
            root,
            policy,
            {
                "prepared_revision": snapshot["head"],
                "version": version,
                "artifacts": artifacts,
            },
        )
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise ProjectReleaseError(
            "release.artifact_gate_failed", "release artifact qualification failed"
        ) from exc
    current = _git_snapshot(root)
    if (
        not current["clean"]
        or current["head"] != snapshot["head"]
        or current["branch"] != snapshot["branch"]
    ):
        raise ProjectReleaseError(
            "release.prepared_stale", "artifact qualification changed prepared source"
        )
    return result


def _verify_release_file_assets(
    root: Path,
    repository: str,
    tag: str,
    artifacts: dict[str, Any],
) -> None:
    import tempfile

    from literate_ai.release_files import file_identity

    for item in artifacts["files"]:
        name = Path(item["path"]).name
        with tempfile.TemporaryDirectory(prefix="litai-asset-verify-") as directory:
            try:
                subprocess.run(
                    [
                        "gh",
                        "release",
                        "download",
                        tag,
                        "--repo",
                        repository,
                        "--pattern",
                        name,
                        "--dir",
                        directory,
                    ],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    timeout=300,
                )
                downloaded = Path(directory) / name
                if (
                    downloaded.is_symlink()
                    or downloaded.stat().st_size != item["size"]
                    or file_identity(downloaded) != item["identity"]
                ):
                    raise ValueError(
                        "published release file differs from qualified bytes"
                    )
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                raise ProjectReleaseError(
                    "release.published_artifact_mismatch",
                    f"cannot verify qualified asset {name}",
                ) from exc


def _build_wheel(root: Path) -> Path | None:
    """Build a distribution wheel from the clean checkout.

    Returns the local wheel path on success, None if the project is not a
    buildable Python distribution (no ``pyproject.toml``/``setup.py``) — a
    non-Python project or test fixture simply gets no wheel asset rather than
    a failed release.
    """
    import shutil
    import tempfile

    if not ((root / "pyproject.toml").is_file() or (root / "setup.py").is_file()):
        return None

    with tempfile.TemporaryDirectory(prefix="litai-wheel-") as wheel_dir:
        try:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "wheel",
                    "--no-deps",
                    "--wheel-dir",
                    wheel_dir,
                    str(root),
                ],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise ProjectReleaseError(
                "release.wheel_build_failed",
                f"Distribution wheel build failed: {exc}",
            ) from exc
        wheels = list(Path(wheel_dir).glob("*.whl"))
        if len(wheels) != 1:
            raise ProjectReleaseError(
                "release.wheel_build_failed",
                f"Expected exactly one wheel, found {len(wheels)}",
            )
        wheel = wheels[0]
        final = (
            ProjectConfigurationStore.context(root).framework_root
            / "_build"
            / wheel.name
        )
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(wheel), str(final))
        return final


def _upload_wheel_asset(root: Path, repository: str, tag: str, wheel: Path) -> None:
    """Upload a wheel as a GitHub Release asset, idempotently.

    ``--clobber`` makes a re-run or resumed publish overwrite an identical
    already-attached asset instead of failing ``release.wheel_upload_failed``
    after the wheel is already present (RELEASE-018-IDEMPOTENT).
    """

    try:
        subprocess.run(
            [
                "gh",
                "release",
                "upload",
                tag,
                str(wheel),
                "--repo",
                repository,
                "--clobber",
            ],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (
        OSError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
    ) as exc:
        raise ProjectReleaseError(
            "release.wheel_upload_failed",
            f"GitHub Release asset upload failed: {exc}",
        ) from exc


def _github_release_evidence(
    root: Path, repository: str, tag: str
) -> dict[str, object] | None:
    """Observe the externally meaningful GitHub release, not only its URL."""

    try:
        completed = subprocess.run(
            (
                "gh",
                "release",
                "view",
                tag,
                "--repo",
                repository,
                "--json",
                "url,isDraft,isPrerelease,body,assets",
            ),
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProjectReleaseError(
            "release.provider_unavailable",
            "GitHub publication requires an authenticated gh command",
        ) from exc
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ProjectReleaseError(
            "release.provider_response_invalid",
            "GitHub release response is not valid JSON",
        ) from exc
    if not isinstance(payload, dict):
        raise ProjectReleaseError(
            "release.provider_response_invalid",
            "GitHub release response must be an object",
        )
    url = payload.get("url")
    body = payload.get("body")
    draft = payload.get("isDraft")
    prerelease = payload.get("isPrerelease")
    assets = payload.get("assets")
    if (
        not isinstance(url, str)
        or not url.strip()
        or not isinstance(body, str)
        or not isinstance(draft, bool)
        or not isinstance(prerelease, bool)
        or not isinstance(assets, list)
    ):
        raise ProjectReleaseError(
            "release.provider_response_invalid",
            "GitHub release response omits URL, state, notes, or assets",
        )
    observed_assets: list[dict[str, object]] = []
    for index, asset in enumerate(assets):
        if not isinstance(asset, dict):
            raise ProjectReleaseError(
                "release.provider_response_invalid",
                f"GitHub release asset {index} must be an object",
            )
        name = asset.get("name")
        size = asset.get("size")
        state = asset.get("state", "uploaded")
        digest = asset.get("digest")
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
            or not isinstance(state, str)
            or (digest is not None and not isinstance(digest, str))
        ):
            raise ProjectReleaseError(
                "release.provider_response_invalid",
                f"GitHub release asset {index} has invalid name, size, state, "
                "or digest",
            )
        observed_assets.append(
            {
                "name": name,
                "size": size,
                "state": state,
                **({"digest": digest} if digest is not None else {}),
            }
        )
    return {
        "url": url.strip(),
        "draft": draft,
        "prerelease": prerelease,
        "notes_present": bool(body.strip()),
        "assets": observed_assets,
    }


def _github_release_url(root: Path, repository: str, tag: str) -> str | None:
    evidence = _github_release_evidence(root, repository, tag)
    return None if evidence is None else str(evidence["url"])


def _expected_wheel_prefix(root: Path, version: str) -> str | None:
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file() or pyproject.is_symlink():
        return None
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ProjectReleaseError(
            "release.package_metadata_invalid",
            "pyproject.toml cannot be read while deriving the required wheel asset",
        ) from exc
    project = data.get("project")
    name = project.get("name") if isinstance(project, dict) else None
    if not isinstance(name, str) or not name.strip():
        return None
    distribution = re.sub(r"[-_.]+", "_", name.strip())
    try:
        normalized_version = str(Version(version))
    except InvalidVersion as exc:
        raise ProjectReleaseError(
            "release.package_metadata_invalid",
            f"release version {version!r} has no PEP 440 form for the required "
            "wheel asset",
        ) from exc
    return f"{distribution}-{normalized_version}-"


def _require_published_github_release(
    root: Path,
    repository: str,
    tag: str,
    *,
    version: str,
    require_wheel: bool,
    prerelease: bool,
) -> dict[str, object]:
    evidence = _github_release_evidence(root, repository, tag)
    if evidence is None:
        raise ProjectReleaseError(
            "release.published_provider_missing",
            f"GitHub release for {tag} is missing; Git publication may be complete",
        )
    if evidence["draft"] or evidence["prerelease"] != prerelease:
        raise ProjectReleaseError(
            "release.published_provider_unstable",
            f"GitHub release for {tag} is unpublished or has "
            "a mismatched prerelease status",
        )
    if not evidence["notes_present"]:
        raise ProjectReleaseError(
            "release.published_notes_missing",
            f"GitHub release for {tag} has no release notes",
        )
    wheel_prefix = _expected_wheel_prefix(root, version) if require_wheel else None
    if wheel_prefix is not None:
        assets = evidence["assets"]
        assert isinstance(assets, list)
        wheel_assets = [
            asset
            for asset in assets
            if isinstance(asset, dict)
            and str(asset.get("name", "")).startswith(wheel_prefix)
            and str(asset.get("name", "")).endswith(".whl")
            and asset.get("state") == "uploaded"
            and isinstance(asset.get("size"), int)
            and int(asset["size"]) > 0
        ]
        if not wheel_assets:
            raise ProjectReleaseError(
                "release.published_asset_missing",
                f"GitHub release for {tag} lacks a nonempty uploaded "
                f"{wheel_prefix}*.whl asset",
            )
    return evidence


def _version_at_most(a: str, b: str, *, scheme: str) -> bool:
    parse = SemanticVersion.parse if scheme == "semver" else Version
    return parse(a) <= parse(b)


def _advance_default_branch_after_publish(
    root: Path,
    policy: ReleasePolicy,
    *,
    published_branch: str,
    published_version: str,
) -> dict[str, object] | None:
    """Best-effort: keep the default branch's version ahead of what just shipped.

    Runs automatically at the end of ``publish_release`` whenever the policy
    declares a ``default_branch`` different from the branch that was just
    published -- the exact gap that let this repository's own ``main`` sit
    at an old version through two real releases before this existed (see
    ``advance_default_branch_version``, the manual equivalent). Isolated in
    a throwaway worktree, never touching the caller's own checkout. Only
    acts when the default branch's own version has not already moved past
    what was just published; when it has, there is nothing to fix. Applies
    exactly one patch bump past the published version -- deliberately not a
    judgment call about the next minor/major target, which stays a manual
    decision via ``litai release advance-default-branch``.

    Failures here are reported in the publication receipt but never raise:
    the release already shipped successfully by this point, and a
    version-marker mismatch on a different branch is a different, lower-
    severity class of problem than a failed release.
    """

    if policy.default_branch is None or policy.default_branch == published_branch:
        return None
    try:
        _git(root, "fetch", policy.remote, policy.default_branch)
        remote_ref = f"{policy.remote}/{policy.default_branch}"
        from literate_ai.adapters.project_worktrees import (
            ProjectWorktreeError,
            ensure_worktree_root_excluded,
            reserve_project_worktree,
        )

        try:
            reservation_cm = reserve_project_worktree(
                root,
                purpose=f"release-advance-{policy.default_branch}",
                branch_or_revision=remote_ref,
            )
        except ProjectWorktreeError as exc:
            raise ProjectReleaseError(
                "release.worktree_placement_failed",
                f"could not reserve project-scoped advance worktree: {exc}",
            ) from exc
        with reservation_cm as reservation:
            ensure_worktree_root_excluded(reservation.location)
            worktree = reservation.path
            _git(root, "worktree", "add", "--detach", str(worktree), remote_ref)
            try:
                current_default = current_release_version(worktree, policy)
                if not _version_at_most(
                    current_default, published_version, scheme=policy.version_scheme
                ):
                    return {
                        "branch": policy.default_branch,
                        "action": "skipped",
                        "reason": "already ahead of the published version",
                        "previous_version": current_default,
                    }
                next_version = _next_version(
                    published_version, "patch", None, scheme=policy.version_scheme
                )
                rendered = tuple(
                    _render_binding(
                        worktree,
                        binding,
                        current_default,
                        next_version,
                        version_scheme=policy.version_scheme,
                    )
                    for binding in (policy.version_authority, *policy.version_mirrors)
                )
                _write_transaction(rendered)
                refreshed_documentation = (
                    _refresh_documentation_authority(worktree, policy)
                    if policy.documentation_authority_paths
                    else ()
                )
                changed = sorted(
                    {
                        *_version_binding_paths(worktree, policy),
                        *(
                            str(path.relative_to(worktree))
                            for path in refreshed_documentation
                        ),
                    }
                )
                _git_in(worktree, "add", *changed)
                _git_in(
                    worktree,
                    "commit",
                    "-m",
                    f"Advance {policy.default_branch} version to {next_version}\n\n"
                    f"{published_branch} just published {published_version}; "
                    f"{policy.default_branch} was still at {current_default}. "
                    "Automatic post-publish advancement -- see "
                    "litai release advance-default-branch for a deliberate "
                    "minor/major bump instead of this default patch step.",
                )
                _git_in(
                    worktree,
                    "push",
                    policy.remote,
                    f"HEAD:refs/heads/{policy.default_branch}",
                )
                pushed_revision = _git_in(worktree, "rev-parse", "HEAD").stdout.strip()
                return {
                    "branch": policy.default_branch,
                    "action": "advanced",
                    "previous_version": current_default,
                    "next_version": next_version,
                    "revision": pushed_revision,
                }
            finally:
                _git(root, "worktree", "remove", "--force", str(worktree), check=False)
    except ProjectReleaseError as exc:
        return {
            "branch": policy.default_branch,
            "action": "failed",
            "reason": exc.message,
        }


def _require_authenticated_release_receipt(root: Path, policy: ReleasePolicy):
    if policy.authenticated_receipt is None:
        return None
    from literate_ai.adapters.release_evidence import verify_release_current_evidence

    try:
        result = verify_release_current_evidence(root, policy.authenticated_receipt)
        _, fresh = load_release_policy(root)
        if fresh.identity != policy.identity:
            raise ValueError("release policy changed during evidence verification")
        return result
    except (ValueError, TypeError, OSError, RecursionError) as exc:
        raise ProjectReleaseError(
            "release.evidence_invalid",
            "current authenticated receipt verification failed",
        ) from exc


def publish_release(
    project: Path,
    prepared_path: Path,
    *,
    authorize_external_write: bool,
    actor: str | None = None,
    break_glass_reason: str | None = None,
) -> dict[str, object]:
    if not authorize_external_write:
        raise ProjectReleaseError(
            "release.external_authorization_required",
            "publish requires --authorize-external-write",
        )
    prepared = _load_record(
        prepared_path, (PREPARED_RELEASE_SCHEMA, LEGACY_PREPARED_RELEASE_SCHEMA)
    )
    root, policy = load_release_policy(project)
    _require_release_placement(root, policy, prepared)
    _require_supported_ci_promotion(policy, "release publication")
    _require_semver_release(policy)
    authorization: dict[str, str | None] | None = None
    if policy.schema == RELEASE_POLICY_SCHEMA:
        _require_pre_release_target(root, policy, str(prepared["version"]))
        prepared_authorization = prepared.get("authorization")
        allow_break_glass = (
            isinstance(prepared_authorization, dict)
            and prepared_authorization.get("mode") == "break-glass"
            and prepared.get("transition") == "patch"
        )
        authorization = _authorize(
            root,
            policy,
            actor=actor,
            operation="release publication",
            allow_break_glass=allow_break_glass,
            break_glass_reason=break_glass_reason,
        )
        if allow_break_glass and (
            prepared_authorization != authorization
            or not _RELEASE_LINE.fullmatch(str(prepared.get("branch", "")))
        ):
            raise ProjectReleaseError(
                "release.authorization_mismatch",
                "break-glass publication must match prepared patch authorization "
                "on an existing release line",
            )
    snapshot = _git_snapshot(root)
    if (
        not snapshot["clean"]
        or snapshot["head"] != prepared["prepared_revision"]
        or snapshot["branch"] != prepared["branch"]
    ):
        raise ProjectReleaseError(
            "release.prepared_stale", "working tree or revision differs from check"
        )
    if policy.identity != prepared["policy_identity"]:
        raise ProjectReleaseError(
            "release.prepared_stale", "release policy differs from check"
        )
    _require_prepared_release_names(policy, prepared)
    authenticated_receipt = _require_authenticated_release_receipt(root, policy)
    if authenticated_receipt != prepared.get("authenticated_receipt_identity"):
        raise ProjectReleaseError(
            "release.evidence_changed",
            "authenticated current receipt differs from check",
        )
    artifacts = _qualified_release_files(root, policy, prepared)
    contributions = _revalidate_release_closure(
        root,
        policy,
        prepared,
        revision=str(snapshot["head"]),
        require_default_branch_ancestry=True,
    )
    tag = str(prepared["tag"])
    if current_release_version(root, policy) != prepared["version"]:
        raise ProjectReleaseError(
            "release.prepared_stale", "release version differs from checked evidence"
        )
    expected_revision = str(prepared["prepared_revision"])
    remote_branch = _remote_branch_revision(
        root, policy.remote, str(snapshot["branch"])
    )
    if remote_branch is not None and remote_branch not in {
        str(prepared["base_revision"]),
        expected_revision,
    }:
        raise ProjectReleaseError(
            "release.remote_branch_conflict",
            "remote branch changed outside this prepared release; fetch and re-plan",
        )
    remote_tag, remote_annotated = _remote_tag_revision(root, policy.remote, tag)
    if remote_tag is not None and (
        remote_tag != expected_revision or not remote_annotated
    ):
        raise ProjectReleaseError(
            "release.remote_tag_conflict", f"remote tag is incompatible: {tag}"
        )
    local_revision = _local_tag_revision(root, tag)
    if _require_authenticated_release_receipt(root, policy) != authenticated_receipt:
        raise ProjectReleaseError(
            "release.evidence_changed", "authenticated receipt changed before tagging"
        )
    if local_revision is None:
        _git(
            root,
            "tag",
            "-s" if policy.signed_tag else "-a",
            tag,
            "-m",
            f"Release {tag}",
        )
    elif local_revision != expected_revision:
        raise ProjectReleaseError(
            "release.local_tag_conflict", f"local tag selects another revision: {tag}"
        )
    _require_local_tag_shape(root, tag, signed=policy.signed_tag)
    if _require_authenticated_release_receipt(root, policy) != authenticated_receipt:
        raise ProjectReleaseError(
            "release.evidence_changed", "authenticated receipt changed before push"
        )
    try:
        if remote_branch != expected_revision:
            _git(root, "push", policy.remote, f"HEAD:refs/heads/{snapshot['branch']}")
        if remote_tag is None:
            _git(root, "push", policy.remote, f"refs/tags/{tag}")
    except ProjectReleaseError as exc:
        raise ProjectReleaseError(
            "release.partial_git_publication",
            "publication may be partial; inspect the remote branch and tag "
            "before retrying",
        ) from exc
    provider_url: str | None = None
    provider_release: dict[str, object] | None = None
    if policy.provider_kind == "github":
        assert policy.provider_repository is not None
        prerelease = _is_prerelease(str(prepared["version"]), policy.version_scheme)
        observed_release = _github_release_evidence(
            root, policy.provider_repository, tag
        )
        provider_url = (
            None if observed_release is None else str(observed_release["url"])
        )
        if observed_release is not None:
            _require_published_github_release(
                root,
                policy.provider_repository,
                tag,
                version=str(prepared["version"]),
                require_wheel=False,
                prerelease=prerelease,
            )
        changelog = _binding_path(root, policy.changelog_path)
        release_notes = _changelog_release_notes(
            changelog.read_text(encoding="utf-8"), str(prepared["version"])
        )
        try:
            completed = None
            if provider_url is None:
                with tempfile.NamedTemporaryFile(
                    "w", suffix=".md", delete=False
                ) as notes_file:
                    notes_file.write(release_notes)
                    notes_path = notes_file.name
                try:
                    completed = subprocess.run(
                        (
                            "gh",
                            "release",
                            "create",
                            tag,
                            "--repo",
                            policy.provider_repository,
                            "--title",
                            tag,
                            "--notes-file",
                            notes_path,
                            "--verify-tag",
                            *(("--prerelease",) if prerelease else ()),
                        ),
                        cwd=root,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=120,
                    )
                finally:
                    os.unlink(notes_path)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProjectReleaseError(
                "release.provider_unavailable",
                "GitHub publication requires an authenticated gh command",
            ) from exc
        if completed is not None and completed.returncode:
            raise ProjectReleaseError(
                "release.partial_provider_publication",
                "Git tag was pushed but GitHub release publication failed; "
                "authenticate gh and retry after inspection",
            )
        if completed is not None:
            provider_url = completed.stdout.strip() or None
    # Build and upload wheel after the GitHub Release exists
    wheel_path: Path | None = None
    if policy.provider_kind == "github" and policy.provider_repository:
        if artifacts is not None:
            # Recheck immediately before publication, after any provider calls.
            _qualified_release_files(root, policy, prepared)
            for item in artifacts["files"]:
                path = root / item["path"]
                _upload_wheel_asset(root, policy.provider_repository, tag, path)
                if item["role"] == "wheel":
                    wheel_path = path
            _verify_release_file_assets(
                root, policy.provider_repository, tag, artifacts
            )
        else:
            wheel_path = _build_wheel(root)
            if wheel_path is not None:
                _upload_wheel_asset(root, policy.provider_repository, tag, wheel_path)
        provider_release = _require_published_github_release(
            root,
            policy.provider_repository,
            tag,
            version=str(prepared["version"]),
            require_wheel=wheel_path is not None,
            prerelease=prerelease,
        )
        provider_url = str(provider_release["url"])
    result: dict[str, object] = {
        "schema": PUBLICATION_RECEIPT_SCHEMA,
        "prepared_release_identity": prepared["identity"],
        "revision": prepared["prepared_revision"],
        "version": prepared["version"],
        "tag": tag,
        "remote": policy.remote,
        "provider": policy.provider_kind,
        "provider_url": provider_url,
        "provider_release": provider_release,
        "default_branch_advance": None,
        "wheel": str(wheel_path) if wheel_path is not None else None,
        "release_class": prepared.get("release_class"),
        "stable_predecessor": prepared.get("stable_predecessor"),
        "collateral": prepared.get("collateral", []),
    }
    if contributions is not None:
        result["contributions"] = contributions
    if authorization is not None:
        result["authorization"] = authorization
    result["identity"] = canonical_identity(result).uri
    return result


def verify_published_release(project: Path, prepared_path: Path) -> dict[str, object]:
    """Prove remote tag, release line, and optional provider match one identity.

    Read-only. Never creates, moves, deletes, or force-pushes a tag.
    """

    prepared = _load_record(
        prepared_path, (PREPARED_RELEASE_SCHEMA, LEGACY_PREPARED_RELEASE_SCHEMA)
    )
    root, policy = load_release_policy(project)
    _require_release_placement(root, policy, prepared)
    _require_supported_ci_promotion(policy, "published-release coverage verification")
    _require_semver_release(policy)
    if policy.identity != prepared["policy_identity"]:
        raise ProjectReleaseError(
            "release.prepared_stale", "release policy differs from check"
        )
    _require_prepared_release_names(policy, prepared)
    branch = str(prepared["branch"])
    artifacts = _qualified_release_files(root, policy, prepared, check_bytes=False)
    tag = str(prepared["tag"])
    expected = str(prepared["prepared_revision"])
    contributions = _revalidate_release_closure(
        root,
        policy,
        prepared,
        revision=expected,
        require_default_branch_ancestry=False,
    )
    remote_tag, remote_annotated = _remote_tag_revision(root, policy.remote, tag)
    if remote_tag is None:
        raise ProjectReleaseError(
            "release.published_tag_missing",
            f"remote {policy.remote!r} has no tag {tag}",
        )
    if remote_tag != expected or not remote_annotated:
        raise ProjectReleaseError(
            "release.published_tag_mismatch",
            f"remote tag {tag} does not select annotated prepared revision {expected}",
        )
    remote_branch = _remote_branch_revision(root, policy.remote, branch)
    if remote_branch != expected:
        raise ProjectReleaseError(
            "release.published_branch_mismatch",
            f"remote branch {branch} does not select prepared revision {expected}",
        )
    provider_url: str | None = None
    provider_release: dict[str, object] | None = None
    if policy.provider_kind == "github":
        assert policy.provider_repository is not None
        provider_release = _require_published_github_release(
            root,
            policy.provider_repository,
            tag,
            version=str(prepared["version"]),
            require_wheel=_expected_wheel_prefix(root, str(prepared["version"]))
            is not None,
            prerelease=_is_prerelease(str(prepared["version"]), policy.version_scheme),
        )
        provider_url = str(provider_release["url"])
        if artifacts is not None:
            _verify_release_file_assets(
                root, policy.provider_repository, tag, artifacts
            )
    if policy.readme_latest_release is not None:
        assert policy.provider_repository is not None
        try:
            verify_remote_release_readme(
                root,
                policy.provider_repository,
                tag=tag,
                prerelease=_is_prerelease(
                    str(prepared["version"]), policy.version_scheme
                ),
                policy=policy.readme_latest_release,
            )
        except ReleaseReadmeError as exc:
            raise ProjectReleaseError(exc.code, exc.message) from exc
    result: dict[str, object] = {
        "schema": PUBLISHED_VERIFICATION_SCHEMA,
        "prepared_release_identity": prepared["identity"],
        "revision": expected,
        "version": prepared["version"],
        "tag": tag,
        "branch": branch,
        "remote": policy.remote,
        "remote_tag_revision": remote_tag,
        "remote_tag_annotated": remote_annotated,
        "remote_branch_revision": remote_branch,
        "provider": policy.provider_kind,
        "provider_url": provider_url,
        "provider_release": provider_release,
        "release_class": prepared.get("release_class"),
        "stable_predecessor": prepared.get("stable_predecessor"),
        "collateral": prepared.get("collateral", []),
    }
    if contributions is not None:
        result["contributions"] = contributions
    result["identity"] = canonical_identity(result).uri
    return result


__all__ = [
    "PREPARED_RELEASE_SCHEMA",
    "LEGACY_PREPARED_RELEASE_SCHEMA",
    "PUBLICATION_RECEIPT_SCHEMA",
    "PUBLISHED_VERIFICATION_SCHEMA",
    "RELEASE_BACKPORT_SCHEMA",
    "RELEASE_BACKPORT_STATUS_SCHEMA",
    "RELEASE_PLAN_SCHEMA",
    "RELEASE_POLICY_FILE",
    "RELEASE_POLICY_SCHEMA",
    "RELEASE_TARGETS",
    "WORKERS_CATALOG_FILE",
    "ProjectReleaseError",
    "ReleasePolicy",
    "VersionBinding",
    "advance_default_branch_version",
    "backport_commits",
    "backport_status",
    "check_release",
    "create_release_candidate",
    "create_release_plan",
    "current_release_version",
    "load_release_policy",
    "merge_release_pull_request",
    "prepare_release",
    "publish_release",
    "release_state",
    "set_release_state",
    "verify_published_release",
]
