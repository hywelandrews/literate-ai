"""Isolated shadow lifecycle qualification, repair, export, and reconciliation."""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

from literate_ai._cache_lock import CacheLockError, exclusive_cache_lock
from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    path_is_link_or_reparse,
    require_safe_directory,
)
from literate_ai.adapters.builders._process import run_bounded_process
from literate_ai.adapters.builders.python import BuildError
from literate_ai.adapters.exclusive_directory import (
    directory_node,
    publish_directory_between_owned_parents_exclusive,
)
from literate_ai.security.isolation.contracts import (
    ContainmentControl,
    ContainmentStage,
    IsolationDecision,
    IsolationDecisionStatus,
    IsolationLevel,
    IsolationObservation,
    IsolationPolicy,
    IsolationRequest,
    StageIsolationRule,
)
from literate_ai.security.isolation.evaluation import evaluate_isolation_policy

from ._parsers import (
    add_shadow_lifecycle_parsers as add_shadow_lifecycle_parsers,
)
from .errors import CliFailure

_MAX_MANIFEST_BYTES = 64 * 1024
_MAX_PATCH_BYTES = 512 * 1024
_MAX_PATCH_OPERATIONS = 64
_MAX_RECORD_BYTES = 512 * 1024
_MAX_RECORDS_PER_BUCKET = 256
_MAX_DECLARED_OUTPUT_BYTES = 16 * 1024 * 1024
_MAX_OUTPUT_PREVIEW_BYTES = 4096
_MAX_PROCESS_STDOUT_BYTES = 2 * 1024 * 1024
_MAX_PROCESS_STDERR_BYTES = 256 * 1024
_MAX_REPLAYS = 5
_DEFAULT_TIMEOUT_SECONDS = 30.0
_MAX_TIMEOUT_SECONDS = 300.0
_SUPPORTED_STAGES = frozenset(
    {"build", "test", "execute", "accept", "package", "retained-harness"}
)
_SUPPORTED_KINDS = frozenset(
    {"build", "test", "execute", "accept", "package", "lint", "docs"}
)
_SAFE_ENV_KEYS = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
    }
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)
_TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:tests?/|test_[^/]+|[^/]+_test\.[^/]+|[^/]+\.(?:test|spec)\.[^/]+|"
    r"conftest\.py|oracle[^/]*\.[^/]+)",
    re.IGNORECASE,
)
_UNITTEST_RAN_RE = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+")
_UNITTEST_SKIP_RE = re.compile(r"skipped=(\d+)")
_UNITTEST_FAIL_RE = re.compile(r"failures=(\d+)")
_UNITTEST_ERR_RE = re.compile(r"errors=(\d+)")
_UNITTEST_EXPECTED_FAIL_RE = re.compile(r"expected failures=(\d+)")
_UNITTEST_UNEXPECTED_SUCCESS_RE = re.compile(r"unexpected successes=(\d+)")
_PYTEST_BANNER_RE = re.compile(r"={3,}\s+(.+?)\s+={3,}")
_PYTEST_SUMMARY_RE = re.compile(
    r"(\d+)\s+(passed|failed|skipped|error|errors|deselected|xfailed|xpassed)\b"
)
_PYTEST_NO_TESTS_RE = re.compile(r"\bno tests ran\b|\bcollected 0 items\b")
_WEAKENING_RE = re.compile(
    r"(?:\b(?:skipTest|unittest\.skip(?:If|Unless)?|expectedFailure|"
    r"pytest\.skip|pytest\.xfail|pytest\.mark\.(?:skip|skipif|xfail))\b|"
    r"from\s+unittest\s+import\s+[^\n]*\b(?:skip(?:If|Unless)?|expectedFailure)\b|"
    r"from\s+pytest\s+import\s+[^\n]*\b(?:skip|xfail|mark)\b|"
    r"@\s*(?:skip(?:If|Unless)?|expectedFailure|mark\.(?:skip|skipif|xfail))\b)"
)
_SHA256_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
_PORTABLE_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_URL_CREDENTIALS_RE = re.compile(r"://[^/@\s]+@")
_ALLOWED_COMPANION_FILES: dict[str, tuple[str, str]] = {
    "repairs": ("repair.patch", "unified_diff_sha256"),
    "exports": ("export.patch", "exported_diff_sha256"),
}


def _shadow_mod():
    from . import shadow

    return shadow


def _canonical_sha256(value: object) -> str:
    return "sha256:" + hashlib.sha256(_shadow_mod()._json_bytes(value)).hexdigest()


def _with_identity(body: dict[str, object], field: str) -> dict[str, object]:
    result = dict(body)
    result[field] = _canonical_sha256(body)
    return result


def _validate_sha256(value: object, code: str, label: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise CliFailure(code, f"{label} must be a canonical sha256 identity")
    return value


def _safe_repo_relpath(
    value: object, code: str = "shadow.path_invalid", *, allow_root: bool = False
) -> str:
    sh = _shadow_mod()
    rel = sh._operation_path(value, allow_root=allow_root)
    if rel == ".":
        return rel
    for segment in rel.split("/"):
        if segment.lower() == ".git":
            raise CliFailure(code, "Repository path cannot target .git administration")
        if any(ord(ch) < 32 or ch in '<>:"|?*' for ch in segment):
            raise CliFailure(code, f"Unsafe path character in {rel!r}")
        if segment.endswith((" ", ".")):
            raise CliFailure(code, f"Unsafe trailing character in path {rel!r}")
        stem = segment.split(".", 1)[0].lower()
        if stem in _WINDOWS_RESERVED_NAMES:
            raise CliFailure(code, f"Reserved Windows path segment in {rel!r}")
    return rel


def _portable_path_key(rel: str) -> str:
    return unicodedata.normalize("NFC", rel).casefold()


def _assert_no_link_ancestors(root: Path, rel: str, code: str) -> Path:
    current = root
    for segment in rel.split("/"):
        current = current / segment
        if path_is_link_or_reparse(current):
            raise CliFailure(code, f"Symlink or reparse point refused at {rel!r}")
    return current


def _validate_upstream_link(value: object) -> str | None:
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 512
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
        or not value.startswith(("https://", "http://"))
        or _URL_CREDENTIALS_RE.search(value)
    ):
        raise CliFailure(
            "shadow.reconcile_invalid",
            "upstream_link must be a bounded credential-free http(s) URL",
        )
    return value.strip()


def _validate_upstream_ref(value: object) -> str | None:
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 256
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    ):
        raise CliFailure(
            "shadow.reconcile_invalid",
            "upstream_ref must be a bounded control-character-free string",
        )
    return value.strip()


def _shadow_bucket(shadow: Path, bucket: str, *, create: bool) -> Path:
    git_dir = shadow / ".git"
    try:
        require_safe_directory(git_dir)
    except UnsafeFilesystemPathError as exc:
        raise CliFailure(
            "shadow.root_invalid", "Shadow Git administration is unsafe"
        ) from exc
    owner = git_dir / "literate-shadow"
    if path_is_link_or_reparse(owner):
        raise CliFailure("shadow.custody_invalid", "Shadow lifecycle owner is unsafe")
    if not owner.exists():
        if not create:
            return owner / bucket
        owner.mkdir(mode=0o700)
    try:
        require_safe_directory(owner)
    except UnsafeFilesystemPathError as exc:
        raise CliFailure(
            "shadow.custody_invalid", "Shadow lifecycle owner is unsafe"
        ) from exc
    target = owner / bucket
    if path_is_link_or_reparse(target):
        raise CliFailure("shadow.custody_invalid", f"Shadow {bucket} root is unsafe")
    if not target.exists():
        if not create:
            return target
        target.mkdir(mode=0o700)
    try:
        require_safe_directory(target)
    except UnsafeFilesystemPathError as exc:
        raise CliFailure(
            "shadow.custody_invalid", f"Shadow {bucket} root is unsafe"
        ) from exc
    return target


def _verify_record_dir_contents(
    record_dir: Path,
    bucket: str,
    filename: str,
    payload: dict[str, object],
) -> None:
    sh = _shadow_mod()
    companion_spec = _ALLOWED_COMPANION_FILES.get(bucket)
    allowed = {filename}
    if companion_spec is not None:
        companion_name, digest_field = companion_spec
        if payload.get(digest_field) is not None:
            allowed.add(companion_name)
    observed: set[str] = set()
    for item in record_dir.iterdir():
        if path_is_link_or_reparse(item) or not item.is_file():
            raise CliFailure(
                "shadow.custody_invalid",
                f"Shadow {bucket} record contains unsafe entry {item.name!r}",
            )
        observed.add(item.name)
    if observed != allowed:
        raise CliFailure(
            "shadow.custody_invalid",
            f"Shadow {bucket} record file inventory disagrees with schema",
        )
    if companion_spec is not None:
        companion_name, digest_field = companion_spec
        expected_digest = payload.get(digest_field)
        if expected_digest is not None:
            raw = sh._bounded_file(record_dir / companion_name, _MAX_PATCH_BYTES)
            actual = "sha256:" + hashlib.sha256(raw).hexdigest()
            if actual != expected_digest:
                raise CliFailure(
                    "shadow.custody_invalid",
                    f"Shadow {bucket} companion file {companion_name!r} digest changed",
                )


def _publish_record(
    shadow: Path,
    bucket: str,
    identity: str,
    filename: str,
    payload: dict[str, object],
    *,
    extra_files: dict[str, bytes] | None = None,
) -> Path:
    sh = _shadow_mod()
    expected_bytes = sh._json_bytes(payload)
    if len(expected_bytes) > _MAX_RECORD_BYTES:
        raise CliFailure(
            "shadow.record_unbounded",
            f"Shadow {bucket} record exceeds {_MAX_RECORD_BYTES} byte custody bound",
        )
    for companion_name, companion_raw in (extra_files or {}).items():
        if len(companion_raw) > _MAX_PATCH_BYTES:
            raise CliFailure(
                "shadow.record_unbounded",
                f"Shadow {bucket} companion file {companion_name!r} exceeds "
                f"{_MAX_PATCH_BYTES} byte custody bound",
            )
    try:
        with exclusive_cache_lock(
            shadow / ".git" / "literate-shadow.lock", timeout_seconds=1.0
        ):
            parent = _shadow_bucket(shadow, bucket, create=True)
            record_dir = parent / identity[7:]
            if record_dir.exists() or path_is_link_or_reparse(record_dir):
                if path_is_link_or_reparse(record_dir) or not record_dir.is_dir():
                    raise CliFailure(
                        "shadow.custody_invalid", f"Shadow {bucket} record is unsafe"
                    )
                existing = sh._bounded_file(record_dir / filename, _MAX_RECORD_BYTES)
                if existing != expected_bytes:
                    raise CliFailure(
                        "shadow.custody_invalid",
                        f"Shadow {bucket} record disagrees with computed identity",
                    )
                _verify_record_dir_contents(record_dir, bucket, filename, payload)
                return record_dir
            existing_count = sum(
                1 for item in parent.iterdir() if not item.name.startswith(".")
            )
            if existing_count >= _MAX_RECORDS_PER_BUCKET:
                raise CliFailure(
                    "shadow.record_unbounded",
                    f"Shadow {bucket} bucket reached maximum of "
                    f"{_MAX_RECORDS_PER_BUCKET} records",
                )
            with tempfile.TemporaryDirectory(
                prefix=f".{bucket}-", dir=parent.parent
            ) as temporary:
                stage = Path(temporary) / "record"
                stage.mkdir(mode=0o700)
                (stage / filename).write_bytes(expected_bytes)
                for name, raw in (extra_files or {}).items():
                    (stage / name).write_bytes(raw)
                try:
                    publish_directory_between_owned_parents_exclusive(
                        stage,
                        record_dir,
                        expected_source=directory_node(stage),
                        expected_source_parent=directory_node(Path(temporary)),
                        expected_destination_parent=directory_node(parent),
                    )
                except FileExistsError:
                    existing = sh._bounded_file(
                        record_dir / filename, _MAX_RECORD_BYTES
                    )
                    if existing != expected_bytes:
                        raise CliFailure(
                            "shadow.custody_invalid",
                            f"Shadow {bucket} record collided with different contents",
                        ) from None
                    _verify_record_dir_contents(record_dir, bucket, filename, payload)
                except (OSError, ValueError) as exc:
                    raise CliFailure(
                        "shadow.custody_invalid",
                        f"Shadow {bucket} record could not be published exclusively",
                    ) from exc
            return record_dir
    except CacheLockError as exc:
        raise CliFailure(
            "shadow.pending_conflict", "Shadow write ownership is unavailable"
        ) from exc


def _verify_shadow_commit_ancestor(shadow: Path, commit: object) -> None:
    sh = _shadow_mod()
    if not isinstance(commit, str) or not re.fullmatch(
        r"(?:[0-9a-f]{40}|[0-9a-f]{64})", commit
    ):
        raise CliFailure(
            "shadow.custody_invalid", "Recorded shadow_commit identity is invalid"
        )
    head = sh._git(shadow, "rev-parse", "HEAD")
    res = sh._bounded_git(
        shadow,
        "merge-base",
        "--is-ancestor",
        commit,
        head,
        timeout=10,
        stdout_limit=4096,
        failure_code="shadow.custody_invalid",
        failure_message="Shadow commit ancestry check failed",
    )
    if res.returncode != 0:
        raise CliFailure(
            "shadow.custody_invalid",
            "Recorded shadow_commit is not an ancestor of shadow HEAD",
        )


def _read_verified_record(
    shadow: Path,
    bucket: str,
    identity: str,
    filename: str,
    schema: str,
    identity_field: str,
) -> dict[str, object]:
    sh = _shadow_mod()
    _validate_sha256(identity, "shadow.record_invalid", identity_field)
    parent = _shadow_bucket(shadow, bucket, create=False)
    record_dir = parent / identity[7:]
    if path_is_link_or_reparse(record_dir) or not record_dir.is_dir():
        raise CliFailure(
            "shadow.record_missing", f"Shadow {bucket} record is missing or unsafe"
        )
    try:
        payload = json.loads(sh._bounded_file(record_dir / filename, _MAX_RECORD_BYTES))
    except (CliFailure, UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.custody_invalid", f"Shadow {bucket} record JSON is invalid"
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != schema
        or payload.get(identity_field) != identity
    ):
        raise CliFailure(
            "shadow.custody_invalid", f"Shadow {bucket} record metadata disagrees"
        )
    unsigned = {key: value for key, value in payload.items() if key != identity_field}
    if _canonical_sha256(unsigned) != identity:
        raise CliFailure(
            "shadow.custody_invalid", f"Shadow {bucket} record digest changed"
        )
    _verify_record_dir_contents(record_dir, bucket, filename, payload)
    _verify_shadow_commit_ancestor(shadow, payload.get("shadow_commit"))
    return payload


def _list_verified_records(
    shadow: Path,
    bucket: str,
    filename: str,
    schema: str,
    identity_field: str,
) -> list[dict[str, object]]:
    parent = _shadow_bucket(shadow, bucket, create=False)
    if not parent.exists():
        return []
    entries = sorted(item.name for item in parent.iterdir())
    if len(entries) > _MAX_RECORDS_PER_BUCKET:
        raise CliFailure(
            "shadow.custody_invalid", f"Shadow {bucket} record count exceeds bound"
        )
    records = []
    for name in entries:
        if not re.fullmatch(r"[0-9a-f]{64}", name):
            raise CliFailure(
                "shadow.custody_invalid",
                f"Shadow {bucket} contains an invalid record entry",
            )
        records.append(
            _read_verified_record(
                shadow, bucket, f"sha256:{name}", filename, schema, identity_field
            )
        )
    return records


def _unbundle_refs(repo: Path, bundle: Path) -> dict[str, str]:
    sh = _shadow_mod()
    output = sh._git(
        repo, "bundle", "unbundle", str(bundle), timeout=90, max_output=256 * 1024
    )
    refs: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            refs[parts[1]] = parts[0]
    return refs


def _git_init_args(commit_hash: str) -> list[str]:
    if len(commit_hash) == 64:
        return ["-c", "init.templateDir=", "init", "--object-format=sha256"]
    return ["-c", "init.templateDir=", "init"]


def _all_shadow_bundle_paths(shadow: Path) -> list[Path]:
    sh = _shadow_mod()
    objects = shadow / ".literate-shadow" / "objects"
    journal_path = shadow / ".literate-shadow" / "journal.jsonl"
    bundles: list[Path] = []
    seen: set[str] = set()
    if journal_path.is_file() and not path_is_link_or_reparse(journal_path):
        raw = sh._bounded_file(journal_path, 1024 * 1024).decode(
            "utf-8", errors="replace"
        )
        for line in reversed(raw.splitlines()):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            identity = event.get("source_bundle_identity")
            if isinstance(identity, str) and identity.startswith("sha256:"):
                name = f"sha256-{identity[7:]}.bundle"
                if name not in seen:
                    seen.add(name)
                    candidate = objects / name
                    if candidate.is_file() and not path_is_link_or_reparse(candidate):
                        bundles.append(candidate)
    return bundles


def _resolve_target_from_shadow(
    shadow_state: dict[str, object],
    *,
    branch: str | None,
    pr_plan: str | None,
    scratch: Path,
    base_branch: str | None = None,
    pin_commit: str | None = None,
) -> dict[str, object]:
    sh = _shadow_mod()
    shadow = Path(str(shadow_state["shadow"]))
    if bool(branch) == bool(pr_plan):
        raise CliFailure(
            "shadow.target_invalid",
            "Specify exactly one of --branch or --pr-plan",
        )
    if pr_plan is not None:
        if base_branch is not None:
            raise CliFailure(
                "shadow.target_invalid",
                "--base-branch cannot be combined with --pr-plan",
            )
        lane_status = sh.status_shadow_pr(
            argparse.Namespace(shadow=str(shadow), plan_identity=pr_plan)
        )
        lane = Path(str(lane_status["lane"]))
        pr = lane_status["pull_request"]
        head_commit = str(pr["head_commit"])
        if pin_commit is not None and pin_commit != head_commit:
            raise CliFailure(
                "shadow.plan_stale",
                "Pinned PR commit disagrees with captured PR lane head",
            )
        base_ref = str(pr["base_ref"])
        base_branch_name = base_ref.removeprefix("refs/heads/")
        return {
            "kind": "pull_request",
            "pr_plan_identity": pr_plan,
            "branch": base_branch_name,
            "base_commit": str(pr["base_commit"]),
            "head_commit": head_commit,
            "repository": lane / "remote.git",
            "shadow_commit": str(shadow_state["shadow_commit"]),
            "source_bundle_identity": str(shadow_state["source_bundle_identity"]),
            "snapshot_current": bool(
                lane_status.get("shadow_snapshot_current")
                and lane_status.get("shadow_upstream_current") is not False
            ),
        }
    assert branch is not None
    ref = f"refs/heads/{branch}"
    selected = {
        str(item["ref"]): str(item["commit"]) for item in shadow_state["branches"]
    }
    if ref not in selected:
        raise CliFailure(
            "shadow.branch_unselected",
            f"Branch {branch!r} is not tracked in this shadow repository",
        )
    commit = selected[ref]
    base_ref = f"refs/heads/{base_branch}" if base_branch is not None else None
    base_commit: str | None = None
    if base_ref is not None:
        if base_ref not in selected:
            raise CliFailure(
                "shadow.branch_unselected",
                f"Base branch {base_branch!r} is not tracked in this shadow repository",
            )
        base_commit = selected[base_ref]
    bundle_digest = str(shadow_state["source_bundle_identity"])
    bundle = (
        shadow / ".literate-shadow" / "objects" / f"sha256-{bundle_digest[7:]}.bundle"
    )
    repo = scratch / "bundle.git"
    repo.mkdir(mode=0o700)
    sh._git(repo, *_git_init_args(commit), "--bare", "-q", str(repo))
    sh._git(repo, "bundle", "verify", str(bundle), timeout=90)
    bundle_refs = _unbundle_refs(repo, bundle)
    if bundle_refs.get(ref) != commit:
        raise CliFailure(
            "shadow.custody_invalid",
            "Shadow bundle branch commit disagrees with registry",
        )
    sh._git(repo, "update-ref", ref, commit)
    observed = sh._git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    if observed != commit:
        raise CliFailure(
            "shadow.custody_invalid",
            "Shadow bundle branch commit disagrees with registry",
        )
    if base_ref is not None and base_commit is not None:
        if bundle_refs.get(base_ref) != base_commit:
            raise CliFailure(
                "shadow.custody_invalid",
                "Shadow bundle base branch commit disagrees with registry",
            )
        sh._git(repo, "update-ref", base_ref, base_commit)
        observed_base = sh._git(repo, "rev-parse", "--verify", f"{base_ref}^{{commit}}")
        if observed_base != base_commit:
            raise CliFailure(
                "shadow.custody_invalid",
                "Shadow bundle base branch commit disagrees with registry",
            )
    effective_head = commit
    if pin_commit is not None and pin_commit != commit:
        found = (
            sh._bounded_git(
                repo,
                "cat-file",
                "-e",
                f"{pin_commit}^{{commit}}",
                timeout=10,
                stdout_limit=1024,
                failure_code="shadow.custody_invalid",
                failure_message="Pinned commit check failed",
            ).returncode
            == 0
        )
        if not found:
            for hist_bundle in _all_shadow_bundle_paths(shadow):
                if hist_bundle == bundle:
                    continue
                _unbundle_refs(repo, hist_bundle)
                if (
                    sh._bounded_git(
                        repo,
                        "cat-file",
                        "-e",
                        f"{pin_commit}^{{commit}}",
                        timeout=10,
                        stdout_limit=1024,
                        failure_code="shadow.custody_invalid",
                        failure_message="Pinned commit check failed",
                    ).returncode
                    == 0
                ):
                    found = True
                    break
        if not found:
            raise CliFailure(
                "shadow.record_missing",
                "Pinned failing commit is not available in shadow custody bundles",
            )
        effective_head = pin_commit
    return {
        "kind": "branch",
        "pr_plan_identity": None,
        "branch": branch,
        "base_commit": base_commit,
        "head_commit": effective_head,
        "branch_tip_commit": commit,
        "repository": repo,
        "shadow_commit": str(shadow_state["shadow_commit"]),
        "source_bundle_identity": bundle_digest,
        "snapshot_current": bool(
            shadow_state.get("local_refs_current")
            and shadow_state.get("remote_refs_current") is not False
        ),
    }


def _load_operation_manifest(manifest_arg: str) -> tuple[dict[str, object], bytes]:
    sh = _shadow_mod()
    manifest_input = Path(manifest_arg).expanduser()
    if path_is_link_or_reparse(manifest_input) or not manifest_input.is_file():
        raise CliFailure(
            "shadow.operation_invalid",
            "Operation manifest must be a real file",
        )
    manifest_path = manifest_input.parent.resolve(strict=True) / manifest_input.name
    manifest_bytes = sh._bounded_file(manifest_path, _MAX_MANIFEST_BYTES)
    try:
        manifest = json.loads(manifest_bytes)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.operation_invalid", "Operation manifest is not valid JSON"
        ) from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != "literate-ai/shadow-operation-manifest@1"
        or not isinstance(manifest.get("operations"), list)
        or not 1 <= len(manifest["operations"]) <= sh._MAX_OPERATIONS
    ):
        raise CliFailure(
            "shadow.operation_invalid", "Operation manifest structure is invalid"
        )
    path_mapping = manifest.get("path_mapping", {})
    if not isinstance(path_mapping, dict) or len(path_mapping) > 256:
        raise CliFailure(
            "shadow.operation_invalid", "Operation manifest path_mapping is invalid"
        )
    for src, dst in path_mapping.items():
        _safe_repo_relpath(src, "shadow.operation_invalid")
        _safe_repo_relpath(dst, "shadow.operation_invalid")
    return manifest, manifest_bytes


def _resolve_tool(name: str) -> str | None:
    if name in {"python", "python3"}:
        return sys.executable
    return shutil.which(name)


def _expand_argv(argv: list[str]) -> list[str]:
    expanded = []
    for token in argv:
        if token == "{python}":
            expanded.append(sys.executable)
        else:
            expanded.append(token)
    return expanded


def _target_platform_tokens() -> tuple[str, str]:
    raw_os = platform.system().lower()
    os_name = {"darwin": "macos", "windows": "windows", "linux": "linux"}.get(
        raw_os, re.sub(r"[^a-z0-9._-]", "-", raw_os) or "unknown"
    )
    raw_arch = platform.machine().lower()
    arch = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "arm64": "arm64",
        "aarch64": "arm64",
    }.get(raw_arch, re.sub(r"[^a-z0-9._-]", "-", raw_arch) or "unknown")
    return os_name, arch


def _probe_bwrap(tool: str) -> bool:
    binds: list[str] = []
    for root in ("/usr", "/lib", "/lib64", "/bin"):
        if Path(root).exists():
            binds.extend(["--ro-bind", root, root])
    true_bin = shutil.which("true") or "/bin/true"
    try:
        res = run_bounded_process(
            [
                tool,
                "--die-with-parent",
                "--new-session",
                "--unshare-all",
                *binds,
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--",
                true_bin,
            ],
            cwd=None,
            environment={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
            timeout_seconds=2.0,
            stdout_limit_bytes=1024,
            stderr_limit_bytes=1024,
            error_prefix="shadow.bwrap_probe",
            terminate_descendants=True,
            trace=False,
        )
        return res.returncode == 0
    except BuildError:
        return False


def _containment_stage_for(shadow_stage: str) -> ContainmentStage:
    if shadow_stage == "build":
        return ContainmentStage.BUILD
    if shadow_stage == "test":
        return ContainmentStage.GENERATED_TEST
    return ContainmentStage.APPLICATION_EXECUTION


def _evaluate_containment(
    operation_id: str,
    subject_identity: str,
    requested_level_name: str,
    shadow_stage: str,
) -> tuple[IsolationDecision, dict[str, object]]:
    level = IsolationLevel(requested_level_name)
    stage = _containment_stage_for(shadow_stage)
    target_os, target_arch = _target_platform_tokens()
    base_controls = (
        ContainmentControl.MINIMAL_ENVIRONMENT,
        ContainmentControl.NO_CREDENTIALS,
        ContainmentControl.OUTPUT_LIMIT,
        ContainmentControl.PROCESS_TREE_TERMINATION,
        ContainmentControl.RESOURCE_LIMITS,
        ContainmentControl.SEPARATE_OUTPUTS,
        ContainmentControl.WALL_TIME_LIMIT,
    )
    policy = IsolationPolicy(
        policy_id="shadow-lifecycle-containment",
        rules=(
            StageIsolationRule(
                stage=ContainmentStage.APPLICATION_EXECUTION,
                minimum_level=IsolationLevel.PROCESS_LIMITED,
                required_controls=base_controls,
            ),
            StageIsolationRule(
                stage=ContainmentStage.BUILD,
                minimum_level=IsolationLevel.PROCESS_LIMITED,
                required_controls=base_controls,
            ),
            StageIsolationRule(
                stage=ContainmentStage.GENERATED_TEST,
                minimum_level=IsolationLevel.PROCESS_LIMITED,
                required_controls=base_controls,
            ),
        ),
        allow_host_yolo=False,
    )
    request = IsolationRequest(
        operation_id=re.sub(r"[^a-z0-9._-]", "-", operation_id.lower())[:64] or "op",
        stage=stage,
        subject_identity=subject_identity,
        target_os=target_os,
        target_architecture=target_arch,
        requested_level=level,
        required_controls=(
            (
                ContainmentControl.NETWORK_DENIED,
                ContainmentControl.NO_DEVICES,
                ContainmentControl.READ_ONLY_INPUTS,
            )
            if level in {IsolationLevel.OS_SANDBOXED, IsolationLevel.VM_ISOLATED}
            else ()
        ),
    )
    observation: IsolationObservation | None = None
    backend_tool: str | None = None
    if level is IsolationLevel.PROCESS_LIMITED:
        observation = IsolationObservation(
            request_identity=request.identity,
            policy_identity=policy.identity,
            backend_id="bounded-process-tree",
            backend_version="1",
            backend_identity=_canonical_sha256({"backend": "bounded-process-tree@1"}),
            execution_identity=_canonical_sha256(
                {
                    "operation": operation_id,
                    "subject": subject_identity,
                    "level": level.value,
                }
            ),
            target_os=target_os,
            target_architecture=target_arch,
            achieved_level=IsolationLevel.PROCESS_LIMITED,
            enforced_controls=base_controls,
            complete=True,
        )
    elif level is IsolationLevel.OS_SANDBOXED:
        candidate_tool = shutil.which("bwrap") if target_os == "linux" else None
        if candidate_tool is not None and _probe_bwrap(candidate_tool):
            backend_tool = candidate_tool
        if backend_tool is not None:
            enforced = tuple(
                sorted(
                    {
                        *base_controls,
                        ContainmentControl.NETWORK_DENIED,
                        ContainmentControl.NO_DEVICES,
                        ContainmentControl.READ_ONLY_INPUTS,
                    },
                    key=lambda item: item.value,
                )
            )
            observation = IsolationObservation(
                request_identity=request.identity,
                policy_identity=policy.identity,
                backend_id="os-sandbox-bwrap",
                backend_version="1",
                backend_identity=_canonical_sha256({"backend_tool": backend_tool}),
                execution_identity=_canonical_sha256(
                    {
                        "operation": operation_id,
                        "subject": subject_identity,
                        "level": level.value,
                    }
                ),
                target_os=target_os,
                target_architecture=target_arch,
                achieved_level=IsolationLevel.OS_SANDBOXED,
                enforced_controls=enforced,
                complete=True,
            )
    decision = evaluate_isolation_policy(request, policy, observation)
    return decision, {
        "requested_level": level.value,
        "status": decision.status.value,
        "reason_code": decision.reason_code,
        "achieved_level": (
            None if decision.achieved_level is None else decision.achieved_level.value
        ),
        "backend_tool": backend_tool,
        "decision_identity": decision.identity,
    }


def _normalize_path_mapping(
    raw_mapping: object, code: str = "shadow.export_mapping_invalid"
) -> dict[str, str]:
    if not raw_mapping:
        return {}
    if not isinstance(raw_mapping, dict):
        raise CliFailure(code, "path_mapping must be a JSON object")
    normalized: dict[str, str] = {}
    keys_folded: set[str] = set()
    targets_folded: set[str] = set()
    for raw_shadow, raw_upstream in raw_mapping.items():
        shadow_key = _safe_repo_relpath(raw_shadow, code)
        upstream_val = _safe_repo_relpath(raw_upstream, code)
        folded_key = _portable_path_key(shadow_key)
        folded_target = _portable_path_key(upstream_val)
        if folded_key in keys_folded:
            raise CliFailure(
                code, f"Ambiguous or colliding shadow path_mapping key {shadow_key!r}"
            )
        if folded_target in targets_folded:
            raise CliFailure(
                code,
                f"Ambiguous or colliding inverse path_mapping target {upstream_val!r}",
            )
        keys_folded.add(folded_key)
        targets_folded.add(folded_target)
        normalized[shadow_key] = upstream_val
    return normalized


def _plan_operations_for_commit(
    repository: Path,
    commit: str,
    manifest: dict[str, object],
    *,
    requested_isolation: str,
    default_timeout: float,
    apply_path_mapping: bool = True,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    sh = _shadow_mod()
    path_mapping = (
        _normalize_path_mapping(
            manifest.get("path_mapping") or {}, "shadow.operation_invalid"
        )
        if apply_path_mapping
        else {}
    )
    planned: list[dict[str, object]] = []
    explicit_gaps: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    total_inputs = 0
    for operation in manifest["operations"]:
        if not isinstance(operation, dict):
            raise CliFailure("shadow.operation_invalid", "Operation must be an object")
        required_keys = {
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
        }
        if not required_keys.issubset(operation):
            raise CliFailure(
                "shadow.operation_invalid",
                "Operation is missing required declaration fields",
            )
        op_id = operation["id"]
        if (
            not isinstance(op_id, str)
            or not _PORTABLE_ID_RE.fullmatch(op_id)
            or op_id in seen_ids
        ):
            raise CliFailure(
                "shadow.operation_invalid", "Operation id is invalid or repeated"
            )
        seen_ids.add(op_id)
        kind = operation["kind"]
        argv = operation["argv"]
        if (
            kind not in _SUPPORTED_KINDS
            or not isinstance(argv, list)
            or not 1 <= len(argv) <= 64
            or any(
                not isinstance(item, str)
                or not item
                or len(item) > 512
                or any(ord(char) < 32 for char in item)
                for item in argv
            )
            or argv[0].startswith("-")
        ):
            raise CliFailure(
                "shadow.operation_invalid", "Operation command or kind is invalid"
            )
        cwd = sh._operation_path(operation["cwd"], allow_root=True)
        cwd_input = (
            {
                "path": ".",
                "state": "bound",
                "mode": "040000",
                "object": sh._git(repository, "rev-parse", f"{commit}^{{tree}}"),
            }
            if cwd == "."
            else sh._operation_input(repository, commit, cwd)
        )
        inputs: dict[str, list[dict[str, str]]] = {}
        for field in ("source_inputs", "dependency_inputs"):
            values = operation[field]
            if not isinstance(values, list) or len(values) > 128:
                raise CliFailure(
                    "shadow.operation_invalid", "Operation inputs are unbounded"
                )
            total_inputs += len(values)
            if total_inputs > sh._MAX_OPERATION_INPUTS:
                raise CliFailure(
                    "shadow.operation_invalid", "Operation input total is unbounded"
                )
            paths = [sh._operation_path(value) for value in values]
            if len(set(paths)) != len(paths):
                raise CliFailure(
                    "shadow.operation_invalid", "Operation input is repeated"
                )
            inputs[field] = [
                {
                    **sh._operation_input(
                        repository, commit, path_mapping.get(path, path)
                    ),
                    "path": path,
                    **(
                        {"upstream_path": path_mapping[path]}
                        if path in path_mapping
                        else {}
                    ),
                }
                for path in paths
            ]
        tools = operation["tool_requirements"]
        outputs = operation["outputs"]
        if (
            not isinstance(tools, list)
            or len(tools) > 64
            or any(
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}", value)
                for value in tools
            )
            or len(set(tools)) != len(tools)
        ):
            raise CliFailure(
                "shadow.operation_invalid", "Operation tool_requirements is invalid"
            )
        if not isinstance(outputs, list) or len(outputs) > 64:
            raise CliFailure("shadow.operation_invalid", "Operation outputs is invalid")
        output_paths = [
            _safe_repo_relpath(value, "shadow.operation_invalid") for value in outputs
        ]
        if len(set(output_paths)) != len(output_paths):
            raise CliFailure("shadow.operation_invalid", "Operation output is repeated")
        oracle = operation["acceptance_oracle"]
        stage = operation["shadow_stage"]
        if (
            not isinstance(oracle, str)
            or len(oracle) > 512
            or any(ord(char) < 32 for char in oracle)
            or not isinstance(stage, str)
            or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", stage)
        ):
            raise CliFailure("shadow.operation_invalid", "Operation mapping is invalid")
        oracle_argv = operation.get("oracle_argv")
        if oracle_argv is not None:
            if (
                not isinstance(oracle_argv, list)
                or not 1 <= len(oracle_argv) <= 64
                or any(
                    not isinstance(item, str)
                    or not item
                    or len(item) > 512
                    or any(ord(char) < 32 for char in item)
                    for item in oracle_argv
                )
                or oracle_argv[0].startswith("-")
            ):
                raise CliFailure(
                    "shadow.operation_invalid", "Operation oracle_argv is invalid"
                )
        op_timeout = operation.get("timeout_seconds", default_timeout)
        if (
            isinstance(op_timeout, bool)
            or not isinstance(op_timeout, (int, float))
            or not 0.1 <= float(op_timeout) <= _MAX_TIMEOUT_SECONDS
        ):
            raise CliFailure(
                "shadow.operation_invalid",
                "Operation timeout_seconds is outside finite bounds",
            )
        require_inventory = operation.get(
            "require_test_inventory", kind in {"test", "accept"}
        )
        allow_skips = operation.get("allow_skips", False)
        if not isinstance(require_inventory, bool) or not isinstance(allow_skips, bool):
            raise CliFailure(
                "shadow.operation_invalid",
                "Operation test-inventory policy flags must be booleans",
            )
        op_gaps: list[dict[str, str]] = []
        if stage not in _SUPPORTED_STAGES:
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "shadow-stage-unsupported",
                    "reason": (
                        f"Shadow stage {stage!r} is not supported on this target"
                    ),
                    "next_action": (
                        "Map to a supported stage or keep as an explicit upstream gap"
                    ),
                }
            )
        if cwd_input["state"] != "bound" or cwd_input.get("mode") != "040000":
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "working-directory-unbound",
                    "reason": (
                        f"Working directory {cwd!r} does not exist in target commit"
                    ),
                    "next_action": "Bind an existing directory in the upstream tree",
                }
            )
        if not inputs["source_inputs"]:
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "source-inputs-unbound",
                    "reason": "Operation declares no source inputs",
                    "next_action": "Declare explicit source_inputs for custody binding",
                }
            )
        if any(item["state"] != "bound" for group in inputs.values() for item in group):
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "input-missing-or-unsafe",
                    "reason": (
                        "One or more declared inputs are absent or unsafe in target "
                        "commit"
                    ),
                    "next_action": (
                        "Correct declared inputs to match tracked regular blobs/trees"
                    ),
                }
            )
        if not oracle:
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "acceptance-oracle-unbound",
                    "reason": "Operation declares no independent acceptance oracle",
                    "next_action": (
                        "Declare an observable acceptance_oracle for this stage"
                    ),
                }
            )
        if not tools:
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "tool-requirements-unbound",
                    "reason": "Operation declares no tool_requirements",
                    "next_action": "Declare explicit required host tools",
                }
            )
        missing_tools = [tool for tool in tools if _resolve_tool(tool) is None]
        subject_id = _canonical_sha256(
            {"commit": commit, "operation": op_id, "argv": argv, "inputs": inputs}
        )
        decision, containment_summary = _evaluate_containment(
            op_id, subject_id, requested_isolation, stage
        )
        if decision.status is not IsolationDecisionStatus.REPORTED_SUFFICIENT:
            op_gaps.append(
                {
                    "operation_id": op_id,
                    "gap_code": "containment-unavailable",
                    "reason": (
                        f"Required isolation level {requested_isolation!r} "
                        f"unavailable ({decision.reason_code})"
                    ),
                    "next_action": (
                        "Run on a worker with the required isolation backend or "
                        "lower requested isolation policy"
                    ),
                }
            )
        explicit_gaps.extend(op_gaps)
        executable = not op_gaps
        planned.append(
            {
                "id": op_id,
                "kind": kind,
                "shadow_stage": stage,
                "argv": argv,
                "cwd": cwd_input,
                "inputs": inputs,
                "tool_requirements": tools,
                "missing_tools": missing_tools,
                "outputs": output_paths,
                "acceptance_oracle": oracle,
                "oracle_argv": oracle_argv,
                "timeout_seconds": float(op_timeout),
                "require_test_inventory": require_inventory,
                "allow_skips": allow_skips,
                "containment": containment_summary,
                "supported": stage in _SUPPORTED_STAGES,
                "executable": executable,
                "gaps": op_gaps,
            }
        )
    return planned, explicit_gaps


def plan_shadow_qualify(args: argparse.Namespace) -> dict[str, object]:
    """Read-only plan mapping upstream operations to shadow stages and gaps."""
    sh = _shadow_mod()
    shadow_state = sh.status_shadow(args)
    manifest, manifest_bytes = _load_operation_manifest(args.manifest)
    raw_replays = getattr(args, "replays", None)
    replays = 2 if raw_replays is None else int(raw_replays)
    if not 1 <= replays <= _MAX_REPLAYS:
        raise CliFailure(
            "shadow.qualify_invalid",
            f"--replays must be between 1 and {_MAX_REPLAYS}",
        )
    raw_timeout = getattr(args, "timeout_seconds", None)
    default_timeout = (
        _DEFAULT_TIMEOUT_SECONDS if raw_timeout is None else float(raw_timeout)
    )
    if not 0.1 <= default_timeout <= _MAX_TIMEOUT_SECONDS:
        raise CliFailure(
            "shadow.qualify_invalid",
            f"--timeout-seconds must be between 0.1 and {_MAX_TIMEOUT_SECONDS}",
        )
    requested_isolation = str(
        getattr(args, "require_isolation", IsolationLevel.PROCESS_LIMITED.value)
        or IsolationLevel.PROCESS_LIMITED.value
    )
    if requested_isolation not in {
        IsolationLevel.PROCESS_LIMITED.value,
        IsolationLevel.OS_SANDBOXED.value,
    }:
        raise CliFailure(
            "shadow.qualify_invalid",
            "Unsupported isolation level; choose process-limited or os-sandboxed",
        )
    with tempfile.TemporaryDirectory(prefix="litai-shadow-qplan-") as temporary:
        target = _resolve_target_from_shadow(
            shadow_state,
            branch=getattr(args, "branch", None),
            pr_plan=getattr(args, "pr_plan", None),
            scratch=Path(temporary).resolve(),
            base_branch=getattr(args, "base_branch", None),
        )
        planned_ops, explicit_gaps = _plan_operations_for_commit(
            Path(target["repository"]),
            str(target["head_commit"]),
            manifest,
            requested_isolation=requested_isolation,
            default_timeout=default_timeout,
        )
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-qualify-plan@1",
        "shadow": shadow_state["shadow"],
        "shadow_commit": target["shadow_commit"],
        "source_bundle_identity": target["source_bundle_identity"],
        "target_kind": target["kind"],
        "branch": target["branch"],
        "pr_plan_identity": target["pr_plan_identity"],
        "base_commit": target["base_commit"],
        "head_commit": target["head_commit"],
        "snapshot_current": bool(target["snapshot_current"]),
        "manifest_identity": "sha256:" + hashlib.sha256(manifest_bytes).hexdigest(),
        "path_mapping": manifest.get("path_mapping", {}),
        "replays": replays,
        "timeout_seconds": default_timeout,
        "requested_isolation": requested_isolation,
        "operations": planned_ops,
        "explicit_gaps": explicit_gaps,
        "complete_coverage": not explicit_gaps,
        "qualification": "unqualified",
        "effect": "read-only; no upstream source was materialized or executed",
    }
    return sh._plan_identity(body)


def _materialize_commit_tree(
    repository: Path,
    commit: str,
    destination: Path,
    *,
    path_mapping: dict[str, str] | None = None,
) -> tuple[list[dict[str, object]], str]:
    sh = _shadow_mod()
    entries, inventory_identity = sh._pr_source_entries(repository, commit)
    normalized_mapping = _normalize_path_mapping(
        path_mapping or {}, "shadow.stage_invalid"
    )
    upstream_to_shadow = {up: sh_p for sh_p, up in normalized_mapping.items()}
    destination.mkdir(mode=0o700, exist_ok=True)
    deadline = time.monotonic() + sh._MAX_STAGE_SECONDS
    projected_entries: list[dict[str, object]] = []
    seen_projected: set[str] = set()
    for entry in entries:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CliFailure("shadow.stage_timeout", "Source materialization timed out")
        upstream_rel = str(entry["path"])
        projected_rel = upstream_to_shadow.get(upstream_rel, upstream_rel)
        folded = _portable_path_key(projected_rel)
        if folded in seen_projected:
            raise CliFailure(
                "shadow.stage_invalid",
                f"Projected shadow path collision at {projected_rel!r}",
            )
        seen_projected.add(folded)
        target = destination / projected_rel
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        blob = sh._pr_source_blob(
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
            stream.write(blob)
            stream.flush()
        projected_entry = dict(entry)
        projected_entry["path"] = projected_rel
        projected_entries.append(projected_entry)
    sh._verify_pr_source_files(destination, projected_entries)
    return projected_entries, inventory_identity


def _snapshot_tree_digests(root: Path) -> dict[str, tuple[int, str, int]]:
    sh = _shadow_mod()
    digests: dict[str, tuple[int, str, int]] = {}
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        cur_path = Path(current)
        if path_is_link_or_reparse(cur_path):
            raise CliFailure(
                "shadow.stage_invalid", "Unsafe symlink in isolated source tree"
            )
        for dname in dirnames:
            dir_path = cur_path / dname
            if path_is_link_or_reparse(dir_path) or not dir_path.is_dir():
                raise CliFailure(
                    "shadow.stage_invalid",
                    "Unsafe directory symlink in isolated source tree",
                )
            rel_dir = dir_path.relative_to(root).as_posix()
            mode = 0 if os.name == "nt" else (dir_path.lstat().st_mode & 0o777)
            digests[f"dir:{rel_dir}"] = (0, "dir", mode)
        for name in filenames:
            file_path = cur_path / name
            if path_is_link_or_reparse(file_path) or not file_path.is_file():
                raise CliFailure(
                    "shadow.stage_invalid", "Unsafe file in isolated source tree"
                )
            rel = file_path.relative_to(root).as_posix()
            raw = sh._bounded_file(file_path, sh._MAX_STAGE_FILE_BYTES)
            mode = 0 if os.name == "nt" else (file_path.lstat().st_mode & 0o777)
            digests[f"file:{rel}"] = (len(raw), hashlib.sha256(raw).hexdigest(), mode)
    return digests


def _copy_isolated_source_tree(source: Path, dest: Path) -> None:
    dest.mkdir(mode=0o700)
    for current, dirnames, filenames in os.walk(source, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != ".git")
        filenames.sort()
        cur_path = Path(current)
        rel_dir = cur_path.relative_to(source)
        target_dir = dest if rel_dir == Path(".") else (dest / rel_dir)
        target_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in filenames:
            src_file = cur_path / name
            if path_is_link_or_reparse(src_file) or not src_file.is_file():
                raise CliFailure(
                    "shadow.stage_invalid", "Unsafe source file refused during copy"
                )
            dst_file = target_dir / name
            raw = src_file.read_bytes()
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(dst_file, flags, 0o600)
            with os.fdopen(fd, "wb") as handle:
                if os.name != "nt":
                    mode = src_file.stat().st_mode
                    os.fchmod(handle.fileno(), 0o700 if (mode & 0o111) else 0o600)
                handle.write(raw)
                handle.flush()


def _build_minimal_environment(
    source_root: Path,
    output_dir: Path,
    home_dir: Path,
    tmp_dir: Path,
    test_report_path: Path,
) -> dict[str, str]:
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        if key.upper() in _SAFE_ENV_KEYS:
            env[key] = value
    env["HOME"] = str(home_dir)
    env["USERPROFILE"] = str(home_dir)
    env["TMPDIR"] = str(tmp_dir)
    env["TEMP"] = str(tmp_dir)
    env["TMP"] = str(tmp_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    env["LITAI_SHADOW_SOURCE_DIR"] = str(source_root)
    env["LITAI_SHADOW_OUTPUT_DIR"] = str(output_dir)
    env["LITAI_SHADOW_TEST_REPORT"] = str(test_report_path)
    return env


def _parse_test_inventory(
    test_report_path: Path, stdout_text: str, stderr_text: str
) -> dict[str, object] | None:
    sh = _shadow_mod()
    if test_report_path.is_file() and not path_is_link_or_reparse(test_report_path):
        try:
            raw = sh._bounded_file(test_report_path, 256 * 1024)
            data = json.loads(raw)
        except (CliFailure, UnicodeError, json.JSONDecodeError):
            return {"source": "report", "valid": False, "reason": "malformed-report"}
        if isinstance(data, dict) and all(
            isinstance(data.get(field), int) and not isinstance(data.get(field), bool)
            for field in ("discovered", "executed", "passed", "failed", "skipped")
        ):
            discovered = int(data["discovered"])
            executed = int(data["executed"])
            passed = int(data["passed"])
            failed = int(data["failed"])
            skipped = int(data["skipped"])
            if (
                min(discovered, executed, passed, failed, skipped) < 0
                or executed > discovered
                or passed + failed + skipped != executed
            ):
                return {
                    "source": "report",
                    "valid": False,
                    "reason": "inconsistent-counts",
                }
            return {
                "source": "report",
                "valid": True,
                "discovered": discovered,
                "executed": executed,
                "passed": passed,
                "failed": failed,
                "skipped": skipped,
                "cases": (
                    list(data["cases"])
                    if isinstance(data.get("cases"), list)
                    and all(isinstance(item, str) for item in data["cases"])
                    else []
                ),
            }
        return {"source": "report", "valid": False, "reason": "schema-invalid"}
    combined = stdout_text + "\n" + stderr_text
    match = _UNITTEST_RAN_RE.search(combined)
    if match:
        executed = int(match.group(1))
        skipped = int(m.group(1)) if (m := _UNITTEST_SKIP_RE.search(combined)) else 0
        failed = int(m.group(1)) if (m := _UNITTEST_FAIL_RE.search(combined)) else 0
        errors = int(m.group(1)) if (m := _UNITTEST_ERR_RE.search(combined)) else 0
        expected_failures = (
            int(m.group(1)) if (m := _UNITTEST_EXPECTED_FAIL_RE.search(combined)) else 0
        )
        unexpected_successes = (
            int(m.group(1))
            if (m := _UNITTEST_UNEXPECTED_SUCCESS_RE.search(combined))
            else 0
        )
        total_skipped = skipped + expected_failures
        total_failed = failed + errors + unexpected_successes
        passed = max(0, executed - total_skipped - total_failed)
        return {
            "source": "unittest-output",
            "valid": True,
            "discovered": executed,
            "executed": executed,
            "passed": passed,
            "failed": total_failed,
            "skipped": total_skipped,
            "cases": [],
        }
    pytest_counts: dict[str, int] = {}
    saw_no_tests = False
    for banner_match in _PYTEST_BANNER_RE.finditer(combined):
        banner = banner_match.group(1)
        if _PYTEST_NO_TESTS_RE.search(banner):
            saw_no_tests = True
        found = _PYTEST_SUMMARY_RE.findall(banner)
        if found:
            pytest_counts = {}
            for count_str, label in found:
                if label in {"failed", "error", "errors", "xpassed"}:
                    key = "failed"
                elif label in {"skipped", "xfailed"}:
                    key = "skipped"
                else:
                    key = label
                pytest_counts[key] = pytest_counts.get(key, 0) + int(count_str)
    if pytest_counts:
        passed = pytest_counts.get("passed", 0)
        failed = pytest_counts.get("failed", 0)
        skipped = pytest_counts.get("skipped", 0)
        deselected = pytest_counts.get("deselected", 0)
        executed = passed + failed + skipped
        return {
            "source": "pytest-output",
            "valid": True,
            "discovered": executed + deselected,
            "executed": executed,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "cases": [],
        }
    if saw_no_tests or _PYTEST_NO_TESTS_RE.search(combined):
        return {
            "source": "pytest-output",
            "valid": True,
            "discovered": 0,
            "executed": 0,
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "cases": [],
        }
    return None


def _run_isolated_command(
    source_root: Path,
    entries: list[dict[str, object]],
    *,
    argv: list[str],
    cwd_rel: str,
    outputs: list[str],
    timeout_seconds: float,
    require_inventory: bool,
    allow_skips: bool,
    check_source_immutability: bool = True,
    isolation_backend_tool: str | None = None,
) -> dict[str, object]:
    sh = _shadow_mod()
    with tempfile.TemporaryDirectory(prefix="litai-shadow-run-") as run_tmp:
        run_root = Path(run_tmp).resolve()
        isolated_source = run_root / "source"
        _copy_isolated_source_tree(source_root, isolated_source)
        pre_snapshot: dict[str, tuple[int, str]] | None = None
        if check_source_immutability and not entries:
            pre_snapshot = _snapshot_tree_digests(isolated_source)
        output_dir = run_root / "outputs"
        home_dir = run_root / "home"
        tmp_dir = run_root / "tmp"
        for directory in (output_dir, home_dir, tmp_dir):
            directory.mkdir(mode=0o700)
        test_report_path = output_dir / ".litai-test-report.json"
        env = _build_minimal_environment(
            isolated_source, output_dir, home_dir, tmp_dir, test_report_path
        )
        cwd_path = isolated_source if cwd_rel == "." else (isolated_source / cwd_rel)
        if path_is_link_or_reparse(cwd_path) or not cwd_path.is_dir():
            return {
                "status": "projection_defect",
                "exit_code": None,
                "duration_seconds": 0.0,
                "reason": "working-directory-missing",
                "stdout_sha256": None,
                "stderr_sha256": None,
                "stdout_preview": "",
                "stderr_preview": "",
                "inventory": None,
                "outputs": {},
                "admitted": False,
            }
        expanded = _expand_argv(argv)
        launch_argv = expanded
        if isolation_backend_tool is not None:
            runtime_binds: list[str] = []
            seen_binds: set[str] = set()
            base_ro_roots = ("/usr", "/lib", "/lib64", "/bin", "/etc/ld.so.cache")
            for root in base_ro_roots:
                if Path(root).exists() and root not in seen_binds:
                    seen_binds.add(root)
                    runtime_binds.extend(["--ro-bind", root, root])
            home_env = os.environ.get("HOME")
            user_home = Path(home_env).resolve() if home_env else None
            unsafe_prefix_strs = {
                "/",
                "/home",
                "/root",
                "/Users",
                "/tmp",
                "/var",
                "/etc",
            }
            for py_candidate in (
                Path(sys.executable),
                Path(sys.executable).resolve(),
            ):
                py_prefix = py_candidate.parent.parent
                if any(
                    py_prefix == Path(r) or py_prefix.is_relative_to(Path(r))
                    for r in base_ro_roots
                ):
                    continue
                if py_prefix.as_posix() in unsafe_prefix_strs or (
                    user_home is not None
                    and (py_prefix == user_home or user_home.is_relative_to(py_prefix))
                ):
                    # Avoid exposing / or $HOME; bind only the interpreter directory.
                    py_prefix = py_candidate.parent
                if (
                    py_prefix.as_posix() in unsafe_prefix_strs
                    or (
                        user_home is not None
                        and (
                            py_prefix == user_home
                            or user_home.is_relative_to(py_prefix)
                        )
                    )
                    or run_root.is_relative_to(py_prefix)
                ):
                    continue
                prefix_str = str(py_prefix)
                if py_prefix.is_dir() and prefix_str not in seen_binds:
                    seen_binds.add(prefix_str)
                    runtime_binds.extend(["--ro-bind", prefix_str, prefix_str])
            launch_argv = [
                isolation_backend_tool,
                "--die-with-parent",
                "--new-session",
                "--unshare-all",
                *runtime_binds,
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--ro-bind",
                str(isolated_source),
                str(isolated_source),
                "--bind",
                str(output_dir),
                str(output_dir),
                "--bind",
                str(home_dir),
                str(home_dir),
                "--bind",
                str(tmp_dir),
                str(tmp_dir),
                "--chdir",
                str(cwd_path),
                "--",
                *expanded,
            ]
        started = time.monotonic()
        try:
            result = run_bounded_process(
                launch_argv,
                cwd=cwd_path,
                environment=env,
                timeout_seconds=timeout_seconds,
                stdout_limit_bytes=_MAX_PROCESS_STDOUT_BYTES,
                stderr_limit_bytes=_MAX_PROCESS_STDERR_BYTES,
                error_prefix="shadow.attempt",
                terminate_descendants=True,
                trace=False,
            )
        except BuildError as exc:
            duration = round(time.monotonic() - started, 4)
            if exc.code == "shadow.attempt_timeout":
                return {
                    "status": "timeout",
                    "exit_code": None,
                    "duration_seconds": duration,
                    "reason": "wall-time-budget-exceeded",
                    "stdout_sha256": None,
                    "stderr_sha256": None,
                    "stdout_preview": "",
                    "stderr_preview": "",
                    "inventory": None,
                    "outputs": {},
                    "admitted": False,
                }
            if exc.code in {
                "shadow.attempt_launch_failed",
                "shadow.attempt_output_limit",
                "shadow.attempt_output_stream",
            }:
                return {
                    "status": "environment_failure",
                    "exit_code": None,
                    "duration_seconds": duration,
                    "reason": exc.code,
                    "stdout_sha256": None,
                    "stderr_sha256": None,
                    "stdout_preview": "",
                    "stderr_preview": "",
                    "inventory": None,
                    "outputs": {},
                    "admitted": False,
                }
            return {
                "status": "failed",
                "exit_code": None,
                "duration_seconds": duration,
                "reason": exc.code,
                "stdout_sha256": None,
                "stderr_sha256": None,
                "stdout_preview": "",
                "stderr_preview": "",
                "inventory": None,
                "outputs": {},
                "admitted": False,
            }
        duration = round(time.monotonic() - started, 4)
        if check_source_immutability:
            mutated = False
            if entries:
                try:
                    sh._verify_pr_source_files(isolated_source, entries)
                except CliFailure:
                    mutated = True
            elif pre_snapshot is not None:
                try:
                    if _snapshot_tree_digests(isolated_source) != pre_snapshot:
                        mutated = True
                except CliFailure:
                    mutated = True
            if mutated:
                return {
                    "status": "projection_defect",
                    "exit_code": result.returncode,
                    "duration_seconds": duration,
                    "reason": "source-tree-mutated-during-execution",
                    "stdout_sha256": "sha256:"
                    + hashlib.sha256(result.stdout).hexdigest(),
                    "stderr_sha256": "sha256:"
                    + hashlib.sha256(result.stderr).hexdigest(),
                    "stdout_preview": result.stdout[:_MAX_OUTPUT_PREVIEW_BYTES].decode(
                        "utf-8", errors="replace"
                    ),
                    "stderr_preview": result.stderr[:_MAX_OUTPUT_PREVIEW_BYTES].decode(
                        "utf-8", errors="replace"
                    ),
                    "inventory": None,
                    "outputs": {},
                    "admitted": False,
                }
        stdout_text = result.stdout.decode("utf-8", errors="replace")
        stderr_text = result.stderr.decode("utf-8", errors="replace")
        stdout_sha = "sha256:" + hashlib.sha256(result.stdout).hexdigest()
        stderr_sha = "sha256:" + hashlib.sha256(result.stderr).hexdigest()
        observed_outputs: dict[str, dict[str, object]] = {}
        missing_outputs: list[str] = []
        resolved_output_root = output_dir.resolve(strict=True)
        for rel in outputs:
            try:
                candidate = _assert_no_link_ancestors(
                    output_dir, rel, "shadow.output_unsafe"
                )
            except CliFailure:
                observed_outputs[rel] = {"present": False, "unsafe": True}
                missing_outputs.append(rel)
                continue
            if candidate.is_file() and not path_is_link_or_reparse(candidate):
                resolved_candidate = candidate.resolve(strict=True)
                try:
                    resolved_candidate.relative_to(resolved_output_root)
                    raw = sh._bounded_file(
                        resolved_candidate, _MAX_DECLARED_OUTPUT_BYTES
                    )
                except (ValueError, CliFailure):
                    observed_outputs[rel] = {"present": False, "unsafe": True}
                    missing_outputs.append(rel)
                    continue
                observed_outputs[rel] = {
                    "present": True,
                    "bytes": len(raw),
                    "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                }
            else:
                observed_outputs[rel] = {"present": False}
                missing_outputs.append(rel)
        inventory = _parse_test_inventory(test_report_path, stdout_text, stderr_text)
        status = "passed"
        reason = "ok"
        admitted = True
        if result.returncode != 0:
            if (
                require_inventory
                and result.returncode == 5
                and inventory is not None
                and inventory.get("valid")
                and int(inventory["executed"]) == 0
                and int(inventory["failed"]) == 0
            ):
                status = "incomplete_green"
                reason = "empty-test-inventory"
                admitted = False
            else:
                status = "failed"
                reason = f"nonzero-exit:{result.returncode}"
                admitted = False
        else:
            if missing_outputs:
                status = "incomplete_green"
                reason = "declared-outputs-missing:" + ",".join(missing_outputs)
                admitted = False
            elif require_inventory:
                if inventory is None or not inventory.get("valid"):
                    status = "incomplete_green"
                    reason = "missing-or-invalid-test-inventory"
                    admitted = False
                elif (
                    int(inventory["discovered"]) <= 0 or int(inventory["executed"]) <= 0
                ):
                    status = "incomplete_green"
                    reason = "empty-test-inventory"
                    admitted = False
                elif int(inventory["executed"]) < int(inventory["discovered"]):
                    status = "incomplete_green"
                    reason = "partial-test-execution"
                    admitted = False
                elif int(inventory["failed"]) > 0:
                    status = "incomplete_green"
                    reason = "reported-failures-with-zero-exit"
                    admitted = False
                elif int(inventory["skipped"]) > 0 and not allow_skips:
                    status = "incomplete_green"
                    reason = "unexplained-skips"
                    admitted = False
                elif int(inventory["passed"]) <= 0:
                    status = "incomplete_green"
                    reason = "zero-passing-tests"
                    admitted = False
        return {
            "status": status,
            "exit_code": result.returncode,
            "duration_seconds": duration,
            "reason": reason,
            "stdout_sha256": stdout_sha,
            "stderr_sha256": stderr_sha,
            "stdout_preview": stdout_text[:_MAX_OUTPUT_PREVIEW_BYTES],
            "stderr_preview": stderr_text[:_MAX_OUTPUT_PREVIEW_BYTES],
            "inventory": inventory,
            "outputs": observed_outputs,
            "admitted": admitted,
        }


def _replay_signature(run: dict[str, object]) -> object:
    inv = run.get("inventory")
    inv_sig = (
        (
            inv.get("valid"),
            inv.get("discovered"),
            inv.get("executed"),
            inv.get("passed"),
            inv.get("failed"),
            inv.get("skipped"),
        )
        if isinstance(inv, dict)
        else None
    )
    outputs = run.get("outputs")
    out_sig = (
        tuple(
            (key, val.get("present"), val.get("sha256"))
            for key, val in sorted(outputs.items())
            if isinstance(val, dict)
        )
        if isinstance(outputs, dict)
        else ()
    )
    return (run["status"], run["exit_code"], run["reason"], inv_sig, out_sig)


def _evaluate_operation_on_tree(
    source_root: Path,
    entries: list[dict[str, object]],
    op: dict[str, object],
    *,
    replays: int,
    base_tree: tuple[Path, list[dict[str, object]]] | None = None,
    check_source_immutability: bool = True,
) -> dict[str, object]:
    if op["gaps"]:
        return {
            "operation_id": op["id"],
            "kind": op["kind"],
            "shadow_stage": op["shadow_stage"],
            "admitted": False,
            "verdict": "gap",
            "causal_class": "unsupported_operation",
            "reproducible": True,
            "uncertain": False,
            "repair_eligible": False,
            "gaps": op["gaps"],
            "replays": [],
            "oracle_run": None,
            "base_run": None,
        }
    if op["missing_tools"]:
        return {
            "operation_id": op["id"],
            "kind": op["kind"],
            "shadow_stage": op["shadow_stage"],
            "admitted": False,
            "verdict": "failed",
            "causal_class": "environment_failure",
            "reproducible": True,
            "uncertain": False,
            "repair_eligible": False,
            "missing_tools": op["missing_tools"],
            "gaps": [],
            "replays": [],
            "oracle_run": None,
            "base_run": None,
        }
    cwd_rel = str(op["cwd"]["path"])
    backend_tool = (
        op.get("containment", {}).get("backend_tool")
        if isinstance(op.get("containment"), dict)
        else None
    )
    replay_runs = []
    for _ in range(replays):
        replay_runs.append(
            _run_isolated_command(
                source_root,
                entries,
                argv=list(op["argv"]),
                cwd_rel=cwd_rel,
                outputs=list(op["outputs"]),
                timeout_seconds=float(op["timeout_seconds"]),
                require_inventory=bool(op["require_test_inventory"]),
                allow_skips=bool(op["allow_skips"]),
                check_source_immutability=check_source_immutability,
                isolation_backend_tool=backend_tool,
            )
        )
    oracle_run = None
    if op.get("oracle_argv"):
        oracle_run = _run_isolated_command(
            source_root,
            entries,
            argv=list(op["oracle_argv"]),
            cwd_rel=cwd_rel,
            outputs=[],
            timeout_seconds=float(op["timeout_seconds"]),
            require_inventory=False,
            allow_skips=True,
            check_source_immutability=check_source_immutability,
            isolation_backend_tool=backend_tool,
        )
    base_run = None
    if base_tree is not None:
        base_root, base_entries = base_tree
        base_run = _run_isolated_command(
            base_root,
            base_entries,
            argv=list(op["argv"]),
            cwd_rel=cwd_rel,
            outputs=list(op["outputs"]),
            timeout_seconds=float(op["timeout_seconds"]),
            require_inventory=bool(op["require_test_inventory"]),
            allow_skips=bool(op["allow_skips"]),
            check_source_immutability=check_source_immutability,
            isolation_backend_tool=backend_tool,
        )

    signatures = {_replay_signature(run) for run in replay_runs}
    if len(signatures) > 1:
        return {
            "operation_id": op["id"],
            "kind": op["kind"],
            "shadow_stage": op["shadow_stage"],
            "admitted": False,
            "verdict": "uncertain",
            "causal_class": "nondeterminism",
            "reproducible": False,
            "uncertain": True,
            "repair_eligible": False,
            "gaps": [],
            "replays": replay_runs,
            "oracle_run": oracle_run,
            "base_run": base_run,
        }

    first = replay_runs[0]
    status = first["status"]
    if status == "passed":
        if oracle_run is not None and not oracle_run["admitted"]:
            oracle_status = str(oracle_run["status"])
            if oracle_status in {"timeout", "environment_failure", "projection_defect"}:
                return {
                    "operation_id": op["id"],
                    "kind": op["kind"],
                    "shadow_stage": op["shadow_stage"],
                    "admitted": False,
                    "verdict": oracle_status,
                    "causal_class": oracle_status,
                    "reproducible": True,
                    "uncertain": False,
                    "repair_eligible": False,
                    "reason": f"oracle-{oracle_status}",
                    "gaps": [],
                    "replays": replay_runs,
                    "oracle_run": oracle_run,
                    "base_run": base_run,
                }
            return {
                "operation_id": op["id"],
                "kind": op["kind"],
                "shadow_stage": op["shadow_stage"],
                "admitted": False,
                "verdict": "incomplete_green",
                "causal_class": "incomplete_green",
                "reproducible": True,
                "uncertain": False,
                "repair_eligible": True,
                "reason": "independent-acceptance-oracle-failed",
                "gaps": [],
                "replays": replay_runs,
                "oracle_run": oracle_run,
                "base_run": base_run,
            }
        return {
            "operation_id": op["id"],
            "kind": op["kind"],
            "shadow_stage": op["shadow_stage"],
            "admitted": True,
            "verdict": "passed",
            "causal_class": None,
            "reproducible": True,
            "uncertain": False,
            "repair_eligible": False,
            "gaps": [],
            "replays": replay_runs,
            "oracle_run": oracle_run,
            "base_run": base_run,
        }
    if status in {"timeout", "environment_failure", "projection_defect"}:
        return {
            "operation_id": op["id"],
            "kind": op["kind"],
            "shadow_stage": op["shadow_stage"],
            "admitted": False,
            "verdict": status,
            "causal_class": status,
            "reproducible": True,
            "uncertain": False,
            "repair_eligible": False,
            "gaps": [],
            "replays": replay_runs,
            "oracle_run": oracle_run,
            "base_run": base_run,
        }
    if status == "incomplete_green":
        return {
            "operation_id": op["id"],
            "kind": op["kind"],
            "shadow_stage": op["shadow_stage"],
            "admitted": False,
            "verdict": "incomplete_green",
            "causal_class": "incomplete_green",
            "reproducible": True,
            "uncertain": False,
            "repair_eligible": True,
            "reason": first["reason"],
            "gaps": [],
            "replays": replay_runs,
            "oracle_run": oracle_run,
            "base_run": base_run,
        }
    # Deterministic nonzero failure: distinguish test_defect vs code_defect.
    if oracle_run is not None and oracle_run["admitted"] and op["kind"] == "test":
        causal_class = "test_defect"
    else:
        causal_class = "code_defect"
    if base_run is None or base_run["status"] in {
        "timeout",
        "environment_failure",
        "projection_defect",
    }:
        regression = None
    else:
        regression = bool(base_run["admitted"])
    return {
        "operation_id": op["id"],
        "kind": op["kind"],
        "shadow_stage": op["shadow_stage"],
        "admitted": False,
        "verdict": "failed",
        "causal_class": causal_class,
        "regression": regression,
        "pre_existing": None if regression is None else (not regression),
        "reproducible": True,
        "uncertain": False,
        "repair_eligible": True,
        "gaps": [],
        "replays": replay_runs,
        "oracle_run": oracle_run,
        "base_run": base_run,
    }


def apply_shadow_qualify(args: argparse.Namespace) -> dict[str, object]:
    """Execute mapped upstream operations in isolated shadow attempts."""
    sh = _shadow_mod()
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required",
            "Shadow qualification execution requires --acknowledge",
        )
    plan = plan_shadow_qualify(args)
    if args.expect_plan != plan["plan_identity"]:
        raise CliFailure(
            "shadow.plan_stale",
            "Shadow qualification plan changed before execution",
        )
    shadow = Path(str(plan["shadow"]))
    shadow_state = sh.status_shadow(args)
    replays = int(plan["replays"])

    with tempfile.TemporaryDirectory(prefix="litai-shadow-attempt-") as temporary:
        scratch = Path(temporary).resolve()
        target = _resolve_target_from_shadow(
            shadow_state,
            branch=getattr(args, "branch", None),
            pr_plan=getattr(args, "pr_plan", None),
            scratch=scratch,
            base_branch=getattr(args, "base_branch", None),
        )
        if (
            target["shadow_commit"] != plan["shadow_commit"]
            or target["head_commit"] != plan["head_commit"]
            or target["base_commit"] != plan["base_commit"]
        ):
            raise CliFailure(
                "shadow.plan_stale",
                "Shadow snapshot changed between qualification plan and apply",
            )
        repo = Path(target["repository"])
        qual_mapping = dict(plan.get("path_mapping") or {})
        head_root = scratch / "head-source"
        head_entries, head_inventory = _materialize_commit_tree(
            repo,
            str(target["head_commit"]),
            head_root,
            path_mapping=qual_mapping,
        )
        base_tree = None
        if target["base_commit"] is not None:
            base_root = scratch / "base-source"
            base_entries, _ = _materialize_commit_tree(
                repo,
                str(target["base_commit"]),
                base_root,
                path_mapping=qual_mapping,
            )
            base_tree = (base_root, base_entries)

        results = []
        for op in plan["operations"]:
            results.append(
                _evaluate_operation_on_tree(
                    head_root,
                    head_entries,
                    op,
                    replays=replays,
                    base_tree=base_tree,
                    check_source_immutability=True,
                )
            )

    has_gaps = bool(plan["explicit_gaps"])
    has_uncertain = any(item["uncertain"] for item in results)
    has_failures = any(
        not item["admitted"] and item["verdict"] not in {"gap", "uncertain"}
        for item in results
    )
    if has_uncertain:
        aggregate = "uncertain"
    elif has_failures:
        aggregate = "failed"
    elif has_gaps:
        aggregate = "partial_supported_only"
    elif not bool(plan["snapshot_current"]):
        aggregate = "admitted_stale_snapshot"
    else:
        aggregate = "admitted_green"

    attempt_body: dict[str, object] = {
        "schema": "literate-ai/shadow-qualify-attempt@1",
        "plan_identity": plan["plan_identity"],
        "shadow_commit": plan["shadow_commit"],
        "source_bundle_identity": plan["source_bundle_identity"],
        "target_kind": plan["target_kind"],
        "branch": plan["branch"],
        "pr_plan_identity": plan["pr_plan_identity"],
        "base_commit": plan["base_commit"],
        "head_commit": plan["head_commit"],
        "snapshot_current": bool(plan["snapshot_current"]),
        "head_inventory_identity": head_inventory,
        "manifest_identity": plan["manifest_identity"],
        "path_mapping": plan["path_mapping"],
        "requested_isolation": plan["requested_isolation"],
        "replays": replays,
        "explicit_gaps": plan["explicit_gaps"],
        "operations": results,
        "verdict": aggregate,
        "complete_upstream_qualification": (
            aggregate == "admitted_green" and bool(plan["snapshot_current"])
        ),
        "live_admission_restorable_from_json": False,
    }
    attempt = _with_identity(attempt_body, "attempt_identity")
    _publish_record(
        shadow,
        "attempts",
        str(attempt["attempt_identity"]),
        "attempt.json",
        attempt,
    )

    recorded_findings: list[dict[str, object]] = []
    for item in results:
        if item["admitted"]:
            continue
        finding_body: dict[str, object] = {
            "schema": "literate-ai/shadow-finding@1",
            "attempt_identity": attempt["attempt_identity"],
            "plan_identity": plan["plan_identity"],
            "shadow_commit": plan["shadow_commit"],
            "target_kind": plan["target_kind"],
            "branch": plan["branch"],
            "pr_plan_identity": plan["pr_plan_identity"],
            "base_commit": plan["base_commit"],
            "head_commit": plan["head_commit"],
            "operation_id": item["operation_id"],
            "kind": item["kind"],
            "shadow_stage": item["shadow_stage"],
            "causal_class": item["causal_class"],
            "reproducible": item["reproducible"],
            "uncertain": item["uncertain"],
            "repair_eligible": item["repair_eligible"],
            "regression": item.get("regression"),
            "pre_existing": item.get("pre_existing"),
            "counterexample": {
                "verdict": item["verdict"],
                "replays": item["replays"],
                "oracle_run": item["oracle_run"],
                "base_run": item["base_run"],
                "gaps": item["gaps"],
            },
        }
        finding = _with_identity(finding_body, "finding_identity")
        _publish_record(
            shadow,
            "findings",
            str(finding["finding_identity"]),
            "finding.json",
            finding,
        )
        recorded_findings.append(
            {
                "finding_identity": finding["finding_identity"],
                "operation_id": finding["operation_id"],
                "causal_class": finding["causal_class"],
                "reproducible": finding["reproducible"],
                "uncertain": finding["uncertain"],
                "repair_eligible": finding["repair_eligible"],
            }
        )

    attempt["findings"] = recorded_findings
    return attempt


def _load_repair_patch(patch_arg: str) -> tuple[dict[str, object], bytes]:
    sh = _shadow_mod()
    patch_input = Path(patch_arg).expanduser()
    if path_is_link_or_reparse(patch_input) or not patch_input.is_file():
        raise CliFailure("shadow.repair_invalid", "Repair patch must be a real file")
    patch_path = patch_input.parent.resolve(strict=True) / patch_input.name
    raw = sh._bounded_file(patch_path, _MAX_PATCH_BYTES)
    try:
        patch = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliFailure(
            "shadow.repair_invalid", "Repair patch is not valid JSON"
        ) from exc
    if (
        not isinstance(patch, dict)
        or patch.get("schema") != "literate-ai/shadow-repair-patch@1"
        or not isinstance(patch.get("rationale"), str)
        or not 1 <= len(patch["rationale"].strip()) <= 2048
        or not isinstance(patch.get("operations"), list)
        or not 1 <= len(patch["operations"]) <= _MAX_PATCH_OPERATIONS
    ):
        raise CliFailure("shadow.repair_invalid", "Repair patch structure is invalid")
    justification = patch.get("modifies_tests_justification")
    if justification is not None and (
        not isinstance(justification, str) or len(justification) > 2048
    ):
        raise CliFailure(
            "shadow.repair_invalid",
            "modifies_tests_justification must be a bounded string or null",
        )
    path_mapping = patch.get("path_mapping", {})
    if not isinstance(path_mapping, dict) or len(path_mapping) > 256:
        raise CliFailure("shadow.repair_invalid", "Repair path_mapping is invalid")
    seen_map_keys: set[str] = set()
    for src, dst in path_mapping.items():
        s_rel = _safe_repo_relpath(src, "shadow.repair_invalid")
        _safe_repo_relpath(dst, "shadow.repair_invalid")
        s_key = _portable_path_key(s_rel)
        if s_key in seen_map_keys:
            raise CliFailure(
                "shadow.repair_invalid",
                "Repair path_mapping has case-colliding source keys",
            )
        seen_map_keys.add(s_key)
    seen_paths: set[str] = set()
    normalized_ops = []
    for item in patch["operations"]:
        if not isinstance(item, dict):
            raise CliFailure(
                "shadow.repair_invalid", "Repair patch operation must be an object"
            )
        action = item.get("action")
        if action not in {"replace", "create", "delete"}:
            raise CliFailure(
                "shadow.repair_invalid",
                "Repair patch action must be replace/create/delete",
            )
        rel = _safe_repo_relpath(item.get("path"), "shadow.repair_invalid")
        portable_key = _portable_path_key(rel)
        if portable_key in seen_paths:
            raise CliFailure(
                "shadow.repair_invalid", "Repair patch repeats or collides target path"
            )
        seen_paths.add(portable_key)
        base_sha = item.get("expected_base_sha256")
        if action in {"replace", "delete"}:
            _validate_sha256(base_sha, "shadow.repair_invalid", "expected_base_sha256")
        elif base_sha is not None:
            raise CliFailure(
                "shadow.repair_invalid",
                "create action cannot specify expected_base_sha256",
            )
        content = item.get("content")
        if action in {"replace", "create"}:
            if (
                not isinstance(content, str)
                or len(content.encode("utf-8")) > _MAX_PATCH_BYTES
            ):
                raise CliFailure(
                    "shadow.repair_invalid",
                    "Repair patch content is missing or unbounded",
                )
        elif content is not None:
            raise CliFailure(
                "shadow.repair_invalid", "delete action cannot specify content"
            )
        executable = item.get("executable", False)
        if not isinstance(executable, bool):
            raise CliFailure(
                "shadow.repair_invalid", "Repair patch executable flag must be boolean"
            )
        normalized_ops.append(
            {
                "action": action,
                "path": rel,
                "expected_base_sha256": base_sha,
                "content": content,
                "executable": executable,
            }
        )
    return {
        "schema": "literate-ai/shadow-repair-patch@1",
        "rationale": patch["rationale"].strip(),
        "modifies_tests_justification": (
            justification.strip()
            if isinstance(justification, str) and justification.strip()
            else None
        ),
        "path_mapping": path_mapping,
        "operations": normalized_ops,
    }, raw


def _count_real_assertions(rel: str, text: str) -> int:
    if rel.lower().endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return 0
        count = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                if isinstance(node.test, ast.Constant) and bool(node.test.value):
                    continue
                count += 1
            elif isinstance(node, ast.Call):
                func = node.func
                name = (
                    func.attr
                    if isinstance(func, ast.Attribute)
                    else (func.id if isinstance(func, ast.Name) else "")
                )
                if name.startswith("assert"):
                    if (
                        name == "assertTrue"
                        and len(node.args) >= 1
                        and isinstance(node.args[0], ast.Constant)
                        and bool(node.args[0].value)
                    ):
                        continue
                    if (
                        name == "assertFalse"
                        and len(node.args) >= 1
                        and isinstance(node.args[0], ast.Constant)
                        and not bool(node.args[0].value)
                    ):
                        continue
                    if (
                        name in {"assertEqual", "assertIs"}
                        and len(node.args) >= 2
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[1], ast.Constant)
                        and node.args[0].value == node.args[1].value
                    ):
                        continue
                    count += 1
        return count
    return len(re.findall(r"\bassert\w*\b", text))


def _count_test_methods(rel: str, text: str) -> int:
    if not rel.lower().endswith(".py"):
        return 0
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    )


def _existing_reconciliations_for_finding(
    shadow: Path, finding_identity: str
) -> list[dict[str, object]]:
    records = _list_verified_records(
        shadow,
        "reconciliations",
        "reconciliation.json",
        "literate-ai/shadow-reconciliation@1",
        "reconciliation_identity",
    )
    return [
        record
        for record in records
        if record.get("finding_identity") == finding_identity
    ]


def _check_test_weakening(
    finding: dict[str, object],
    patch: dict[str, object],
    source_root: Path | None = None,
    *,
    path_mapping: dict[str, str] | None = None,
) -> None:
    normalized_mapping = _normalize_path_mapping(
        path_mapping or {}, "shadow.repair_invalid"
    )
    for item in patch["operations"]:
        rel = str(item["path"])
        upstream_rel = normalized_mapping.get(rel, rel)
        if not (_TEST_FILE_RE.search(rel) or _TEST_FILE_RE.search(upstream_rel)):
            continue
        justification = patch.get("modifies_tests_justification")
        if not justification:
            raise CliFailure(
                "shadow.repair_test_weakening_refused",
                "Modifying tests requires independent modifies_tests_justification",
            )
        if item["action"] == "delete":
            raise CliFailure(
                "shadow.repair_test_weakening_refused",
                "Deleting a test file cannot resolve a shadow finding",
            )
        new_text = str(item["content"])
        if _WEAKENING_RE.search(new_text):
            raise CliFailure(
                "shadow.repair_test_weakening_refused",
                "Adding test skips or xfails cannot resolve a shadow finding",
            )
        if source_root is not None and item["action"] == "replace":
            old_path = _assert_no_link_ancestors(
                source_root, rel, "shadow.repair_base_mismatch"
            )
            if old_path.is_file():
                old_text = old_path.read_text(encoding="utf-8", errors="replace")
                lang_path = rel if rel.lower().endswith(".py") else upstream_rel
                old_asserts = _count_real_assertions(lang_path, old_text)
                new_asserts = _count_real_assertions(lang_path, new_text)
                if old_asserts > 0 and new_asserts == 0:
                    raise CliFailure(
                        "shadow.repair_test_weakening_refused",
                        "Removing all non-trivial assertions from a test cannot "
                        "resolve a finding",
                    )
                old_methods = _count_test_methods(lang_path, old_text)
                new_methods = _count_test_methods(lang_path, new_text)
                if old_methods > 0 and new_methods < old_methods:
                    raise CliFailure(
                        "shadow.repair_test_weakening_refused",
                        "Deleting existing test cases cannot resolve a shadow finding",
                    )


def _has_blocking_gap(explicit_gaps: list[dict[str, object]]) -> bool:
    return any(
        gap.get("gap_code") != "shadow-stage-unsupported" for gap in explicit_gaps
    )


def plan_shadow_repair(args: argparse.Namespace) -> dict[str, object]:
    """Plan a targeted shadow repair bound to a proven, repair-eligible finding."""
    sh = _shadow_mod()
    shadow_state = sh.status_shadow(args)
    shadow = Path(str(shadow_state["shadow"]))
    finding = _read_verified_record(
        shadow,
        "findings",
        args.finding,
        "finding.json",
        "literate-ai/shadow-finding@1",
        "finding_identity",
    )
    if not finding.get("repair_eligible"):
        raise CliFailure(
            "shadow.repair_ineligible",
            f"Finding with causal class {finding.get('causal_class')!r} is not "
            "eligible for automatic repair",
        )
    attempt = _read_verified_record(
        shadow,
        "attempts",
        str(finding["attempt_identity"]),
        "attempt.json",
        "literate-ai/shadow-qualify-attempt@1",
        "attempt_identity",
    )
    prior_reconciliations = _existing_reconciliations_for_finding(
        shadow, str(finding["finding_identity"])
    )
    allow_after_rejection = bool(getattr(args, "allow_after_rejection", False))
    for record in prior_reconciliations:
        disposition = record.get("disposition")
        if disposition in {"accepted", "superseded_by_upstream"}:
            raise CliFailure(
                "shadow.repair_already_reconciled",
                "Finding has already been reconciled as resolved upstream",
            )
        if (
            disposition in {"rejected", "rejected_contested_green"}
            and not allow_after_rejection
        ):
            raise CliFailure(
                "shadow.repair_duplicate_refused",
                "Finding has a retained upstream rejection; pass "
                "--allow-after-rejection only for a new evidence-backed revision",
            )
    patch, patch_bytes = _load_repair_patch(args.patch)
    manifest, manifest_bytes = _load_operation_manifest(args.manifest)
    manifest_id = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
    if manifest_id != attempt.get("manifest_identity"):
        raise CliFailure(
            "shadow.manifest_mismatch",
            "Repair manifest must match the finding attempt manifest",
        )
    requested_isolation = str(
        getattr(args, "require_isolation", IsolationLevel.PROCESS_LIMITED.value)
        or IsolationLevel.PROCESS_LIMITED.value
    )
    if requested_isolation not in {
        IsolationLevel.PROCESS_LIMITED.value,
        IsolationLevel.OS_SANDBOXED.value,
    }:
        raise CliFailure(
            "shadow.repair_invalid",
            "Unsupported isolation level; choose process-limited or os-sandboxed",
        )
    with tempfile.TemporaryDirectory(prefix="litai-shadow-rplan-") as temporary:
        scratch = Path(temporary).resolve()
        target = _resolve_target_from_shadow(
            shadow_state,
            branch=(
                str(finding["branch"]) if finding["target_kind"] == "branch" else None
            ),
            pr_plan=(
                str(finding["pr_plan_identity"])
                if finding["target_kind"] == "pull_request"
                else None
            ),
            scratch=scratch,
            pin_commit=str(finding["head_commit"]),
        )
        lane_source = scratch / "plan-source"
        manifest_mapping = _normalize_path_mapping(
            manifest.get("path_mapping") or {}, "shadow.export_mapping_invalid"
        )
        patch_mapping = _normalize_path_mapping(
            patch.get("path_mapping") or {}, "shadow.export_mapping_invalid"
        )
        if manifest_mapping and patch_mapping and manifest_mapping != patch_mapping:
            raise CliFailure(
                "shadow.export_mapping_invalid",
                "Patch path_mapping disagrees with manifest path_mapping",
            )
        repair_mapping = manifest_mapping or patch_mapping
        _materialize_commit_tree(
            Path(target["repository"]),
            str(finding["head_commit"]),
            lane_source,
            path_mapping=repair_mapping,
        )
        _check_test_weakening(
            finding,
            patch,
            source_root=lane_source,
            path_mapping=repair_mapping,
        )
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-repair-plan@1",
        "shadow": shadow_state["shadow"],
        "shadow_commit": shadow_state["shadow_commit"],
        "finding_identity": finding["finding_identity"],
        "attempt_identity": finding["attempt_identity"],
        "target_kind": finding["target_kind"],
        "branch": finding["branch"],
        "pr_plan_identity": finding["pr_plan_identity"],
        "base_commit": finding["base_commit"],
        "head_commit": finding["head_commit"],
        "operation_id": finding["operation_id"],
        "causal_class": finding["causal_class"],
        "patch_identity": "sha256:" + hashlib.sha256(patch_bytes).hexdigest(),
        "manifest_identity": manifest_id,
        "requested_isolation": requested_isolation,
        "rationale": patch["rationale"],
        "touched_paths": [item["path"] for item in patch["operations"]],
        "path_mapping": repair_mapping,
        "effect": "read-only; no shadow repair lane was modified or executed",
    }
    return sh._plan_identity(body)


def _apply_patch_to_tree(
    source_root: Path, patch: dict[str, object]
) -> tuple[list[dict[str, object]], str]:
    resolved_root = source_root.resolve(strict=True)
    diff_chunks: list[str] = []
    file_records: list[dict[str, object]] = []
    for item in patch["operations"]:
        rel = _safe_repo_relpath(item["path"], "shadow.repair_invalid")
        target = _assert_no_link_ancestors(
            source_root, rel, "shadow.repair_base_mismatch"
        )
        action = str(item["action"])
        if action in {"replace", "delete"}:
            if not target.is_file() or path_is_link_or_reparse(target):
                raise CliFailure(
                    "shadow.repair_base_mismatch",
                    f"Patch target {rel!r} is missing in failing commit",
                )
            try:
                target.resolve(strict=True).relative_to(resolved_root)
            except ValueError as exc:
                raise CliFailure(
                    "shadow.repair_base_mismatch",
                    f"Patch target {rel!r} escapes source tree",
                ) from exc
            old_bytes = target.read_bytes()
            old_sha = "sha256:" + hashlib.sha256(old_bytes).hexdigest()
            if old_sha != item["expected_base_sha256"]:
                raise CliFailure(
                    "shadow.repair_base_mismatch",
                    f"Patch expected_base_sha256 does not match {rel!r}",
                )
            old_text = old_bytes.decode("utf-8", errors="replace")
            if action == "delete":
                target.unlink()
                diff_chunks.extend(
                    difflib.unified_diff(
                        old_text.splitlines(keepends=True),
                        [],
                        fromfile=f"a/{rel}",
                        tofile="/dev/null",
                    )
                )
                file_records.append(
                    {
                        "action": "delete",
                        "path": rel,
                        "old_sha256": old_sha,
                        "new_sha256": None,
                    }
                )
            else:
                new_bytes = str(item["content"]).encode("utf-8")
                target.write_bytes(new_bytes)
                if os.name != "nt":
                    target.chmod(0o700 if item["executable"] else 0o600)
                new_sha = "sha256:" + hashlib.sha256(new_bytes).hexdigest()
                diff_chunks.extend(
                    difflib.unified_diff(
                        old_text.splitlines(keepends=True),
                        str(item["content"]).splitlines(keepends=True),
                        fromfile=f"a/{rel}",
                        tofile=f"b/{rel}",
                    )
                )
                file_records.append(
                    {
                        "action": "replace",
                        "path": rel,
                        "old_sha256": old_sha,
                        "new_sha256": new_sha,
                    }
                )
        else:
            if target.exists() or path_is_link_or_reparse(target):
                raise CliFailure(
                    "shadow.repair_base_mismatch",
                    f"Patch create target {rel!r} already exists",
                )
            # Walk and create missing parent directories safely one segment at a time
            # while verifying containment under resolved_root BEFORE mkdir.
            cur_dir = resolved_root
            for part in rel.split("/")[:-1]:
                cur_dir = cur_dir / part
                if path_is_link_or_reparse(cur_dir):
                    raise CliFailure(
                        "shadow.repair_base_mismatch",
                        f"Symlink or reparse point refused at {rel!r}",
                    )
                try:
                    cur_dir.relative_to(resolved_root)
                except ValueError as exc:
                    raise CliFailure(
                        "shadow.repair_base_mismatch",
                        f"Patch create target {rel!r} escapes source tree",
                    ) from exc
                if not cur_dir.exists():
                    cur_dir.mkdir(mode=0o700)
                elif not cur_dir.is_dir():
                    raise CliFailure(
                        "shadow.repair_base_mismatch",
                        f"Patch create parent {rel!r} is not a directory",
                    )
            try:
                target.parent.resolve(strict=True).relative_to(resolved_root)
            except ValueError as exc:
                raise CliFailure(
                    "shadow.repair_base_mismatch",
                    f"Patch create target {rel!r} escapes source tree",
                ) from exc
            new_bytes = str(item["content"]).encode("utf-8")
            target.write_bytes(new_bytes)
            if os.name != "nt":
                target.chmod(0o700 if item["executable"] else 0o600)
            new_sha = "sha256:" + hashlib.sha256(new_bytes).hexdigest()
            diff_chunks.extend(
                difflib.unified_diff(
                    [],
                    str(item["content"]).splitlines(keepends=True),
                    fromfile="/dev/null",
                    tofile=f"b/{rel}",
                )
            )
            file_records.append(
                {
                    "action": "create",
                    "path": rel,
                    "old_sha256": None,
                    "new_sha256": new_sha,
                }
            )
    return file_records, "".join(diff_chunks)


def apply_shadow_repair(args: argparse.Namespace) -> dict[str, object]:
    """Apply and verify a targeted repair inside an isolated shadow lane."""
    sh = _shadow_mod()
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required",
            "Shadow repair execution requires --acknowledge",
        )
    plan = plan_shadow_repair(args)
    if args.expect_plan != plan["plan_identity"]:
        raise CliFailure("shadow.plan_stale", "Shadow repair plan changed before apply")
    shadow = Path(str(plan["shadow"]))
    shadow_state = sh.status_shadow(args)
    finding = _read_verified_record(
        shadow,
        "findings",
        args.finding,
        "finding.json",
        "literate-ai/shadow-finding@1",
        "finding_identity",
    )
    patch, patch_bytes = _load_repair_patch(args.patch)
    manifest, manifest_bytes = _load_operation_manifest(args.manifest)
    if (
        "sha256:" + hashlib.sha256(patch_bytes).hexdigest() != plan["patch_identity"]
        or "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
        != plan["manifest_identity"]
    ):
        raise CliFailure(
            "shadow.plan_stale",
            "Repair patch or manifest changed between plan and apply",
        )
    raw_replays = getattr(args, "replays", None)
    replays = 2 if raw_replays is None else int(raw_replays)
    if not 1 <= replays <= _MAX_REPLAYS:
        raise CliFailure(
            "shadow.repair_invalid",
            f"--replays must be between 1 and {_MAX_REPLAYS}",
        )
    requested_isolation = str(plan["requested_isolation"])
    repair_mapping = dict(plan.get("path_mapping") or {})

    with tempfile.TemporaryDirectory(prefix="litai-shadow-repair-") as temporary:
        scratch = Path(temporary).resolve()
        target = _resolve_target_from_shadow(
            shadow_state,
            branch=(
                str(finding["branch"]) if finding["target_kind"] == "branch" else None
            ),
            pr_plan=(
                str(finding["pr_plan_identity"])
                if finding["target_kind"] == "pull_request"
                else None
            ),
            scratch=scratch,
            pin_commit=str(finding["head_commit"]),
        )
        repo = Path(target["repository"])
        lane_source = scratch / "repaired-source"
        _materialize_commit_tree(
            repo,
            str(finding["head_commit"]),
            lane_source,
            path_mapping=repair_mapping,
        )
        _check_test_weakening(
            finding,
            patch,
            source_root=lane_source,
            path_mapping=repair_mapping,
        )
        file_records, unified_diff = _apply_patch_to_tree(lane_source, patch)

        effective_manifest = dict(manifest)
        effective_manifest["path_mapping"] = repair_mapping
        planned_ops, explicit_gaps = _plan_operations_for_commit(
            repo,
            str(finding["head_commit"]),
            effective_manifest,
            requested_isolation=requested_isolation,
            default_timeout=_DEFAULT_TIMEOUT_SECONDS,
        )
        # Re-run all executable operations (reproducer + regressions + oracles)
        # on isolated copies of the repaired shadow lane with immutability checks.
        op_results = []
        for op in planned_ops:
            op_results.append(
                _evaluate_operation_on_tree(
                    lane_source,
                    [],
                    op,
                    replays=replays,
                    base_tree=None,
                    check_source_immutability=True,
                )
            )

    reproducer_result = next(
        (
            item
            for item in op_results
            if item["operation_id"] == finding["operation_id"]
        ),
        None,
    )
    supported_results = [item for item in op_results if item["verdict"] != "gap"]
    shadow_verified = bool(
        not _has_blocking_gap(explicit_gaps)
        and reproducer_result is not None
        and reproducer_result["admitted"]
        and supported_results
        and all(item["admitted"] for item in supported_results)
    )
    repair_body: dict[str, object] = {
        "schema": "literate-ai/shadow-repair@1",
        "plan_identity": plan["plan_identity"],
        "shadow_commit": plan["shadow_commit"],
        "finding_identity": finding["finding_identity"],
        "attempt_identity": finding["attempt_identity"],
        "target_kind": finding["target_kind"],
        "branch": finding["branch"],
        "pr_plan_identity": finding["pr_plan_identity"],
        "base_commit": finding["base_commit"],
        "head_commit": finding["head_commit"],
        "operation_id": finding["operation_id"],
        "patch_identity": plan["patch_identity"],
        "manifest_identity": plan["manifest_identity"],
        "requested_isolation": requested_isolation,
        "rationale": patch["rationale"],
        "modifies_tests_justification": patch["modifies_tests_justification"],
        "path_mapping": plan["path_mapping"],
        "patch_operations": patch["operations"],
        "file_records": file_records,
        "unified_diff_sha256": "sha256:"
        + hashlib.sha256(unified_diff.encode("utf-8")).hexdigest(),
        "explicit_gaps": explicit_gaps,
        "complete_coverage": not explicit_gaps,
        "operations": op_results,
        "shadow_verified": shadow_verified,
        "upstream_verified": False,
        "upstream_accepted": False,
    }
    repair = _with_identity(repair_body, "repair_identity")
    _publish_record(
        shadow,
        "repairs",
        str(repair["repair_identity"]),
        "repair.json",
        repair,
        extra_files={"repair.patch": unified_diff.encode("utf-8")},
    )
    return repair


def _inverse_map_manifest_for_upstream(
    manifest: dict[str, object], path_mapping: dict[str, str]
) -> dict[str, object]:
    normalized = _normalize_path_mapping(path_mapping, "shadow.export_mapping_invalid")
    if not normalized:
        return manifest
    mapped_ops: list[dict[str, object]] = []
    for raw_op in manifest["operations"]:
        if not isinstance(raw_op, dict):
            mapped_ops.append(raw_op)
            continue
        op = dict(raw_op)
        for field in ("source_inputs", "dependency_inputs"):
            if isinstance(op.get(field), list):
                op[field] = [normalized.get(str(p), p) for p in op[field]]
        if isinstance(op.get("argv"), list):
            op["argv"] = [normalized.get(str(tok), tok) for tok in op["argv"]]
        if isinstance(op.get("oracle_argv"), list):
            op["oracle_argv"] = [
                normalized.get(str(tok), tok) for tok in op["oracle_argv"]
            ]
        mapped_ops.append(op)
    updated = dict(manifest)
    updated["path_mapping"] = {}
    updated["operations"] = mapped_ops
    return updated


def _inverse_map_operations(
    patch_operations: list[dict[str, object]], path_mapping: dict[str, str]
) -> list[dict[str, object]]:
    normalized_mapping = _normalize_path_mapping(
        path_mapping, "shadow.export_mapping_invalid"
    )
    mapping_targets_folded = {
        _portable_path_key(val) for val in normalized_mapping.values()
    }

    mapped_ops: list[dict[str, object]] = []
    seen_upstream: set[str] = set()
    seen_casefold: set[str] = set()
    for item in patch_operations:
        shadow_path = _safe_repo_relpath(item["path"], "shadow.export_mapping_invalid")
        if shadow_path in normalized_mapping:
            upstream_path = normalized_mapping[shadow_path]
        else:
            upstream_path = shadow_path
            if _portable_path_key(upstream_path) in mapping_targets_folded:
                raise CliFailure(
                    "shadow.export_mapping_invalid",
                    f"Unmapped path {shadow_path!r} collides with mapped target",
                )
        folded = _portable_path_key(upstream_path)
        if upstream_path in seen_upstream or folded in seen_casefold:
            raise CliFailure(
                "shadow.export_mapping_invalid",
                f"Ambiguous or colliding inverse mapping for {upstream_path!r}",
            )
        seen_upstream.add(upstream_path)
        seen_casefold.add(folded)
        mapped = dict(item)
        mapped["shadow_path"] = shadow_path
        mapped["upstream_path"] = upstream_path
        mapped_ops.append(mapped)
    return mapped_ops


def plan_shadow_repair_export(args: argparse.Namespace) -> dict[str, object]:
    """Read-only plan to inverse-map and rebase a verified shadow repair."""
    sh = _shadow_mod()
    shadow_state = sh.status_shadow(args)
    shadow = Path(str(shadow_state["shadow"]))
    repair = _read_verified_record(
        shadow,
        "repairs",
        args.repair,
        "repair.json",
        "literate-ai/shadow-repair@1",
        "repair_identity",
    )
    if not repair.get("shadow_verified"):
        raise CliFailure(
            "shadow.export_unverified_repair",
            "Only a shadow-verified repair may be exported upstream",
        )
    manifest, manifest_bytes = _load_operation_manifest(args.manifest)
    manifest_id = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
    if manifest_id != repair.get("manifest_identity"):
        raise CliFailure(
            "shadow.manifest_mismatch",
            "Export manifest must match the verified shadow repair manifest",
        )
    requested_isolation = str(
        getattr(args, "require_isolation", IsolationLevel.PROCESS_LIMITED.value)
        or IsolationLevel.PROCESS_LIMITED.value
    )
    if requested_isolation not in {
        IsolationLevel.PROCESS_LIMITED.value,
        IsolationLevel.OS_SANDBOXED.value,
    }:
        raise CliFailure(
            "shadow.export_invalid",
            "Unsupported isolation level; choose process-limited or os-sandboxed",
        )
    mapped_ops = _inverse_map_operations(
        list(repair["patch_operations"]),
        dict(repair.get("path_mapping") or {}),
    )
    registry = json.loads(
        sh._bounded_file(shadow / ".literate-shadow" / "registry.json", 64 * 1024)
    )
    upstream = sh._upstream_root(str(registry["upstream"]))
    forge = sh._forge_identity(
        sh._git(upstream, "config", "--local", "--get", "remote.origin.url")
    )
    if forge != registry.get("forge"):
        raise CliFailure("shadow.forge_changed", "Upstream forge identity changed")
    target_branch = str(args.target_branch)
    current_target_commit = sh._branch_commit(upstream, target_branch)
    original_commit = str(repair["head_commit"])
    body: dict[str, object] = {
        "schema": "literate-ai/shadow-repair-export-plan@1",
        "shadow": shadow_state["shadow"],
        "shadow_commit": shadow_state["shadow_commit"],
        "repair_identity": repair["repair_identity"],
        "finding_identity": repair["finding_identity"],
        "upstream": str(upstream),
        "target_branch": target_branch,
        "original_commit": original_commit,
        "current_target_commit": current_target_commit,
        "base_drift_detected": current_target_commit != original_commit,
        "manifest_identity": manifest_id,
        "requested_isolation": requested_isolation,
        "mapped_paths": [
            {"shadow_path": item["shadow_path"], "upstream_path": item["upstream_path"]}
            for item in mapped_ops
        ],
        "effect": "read-only; no upstream checkout was created or modified",
    }
    return sh._plan_identity(body)


def _git_export_env() -> dict[str, str]:
    return {
        "GIT_AUTHOR_NAME": "Literate AI Shadow",
        "GIT_AUTHOR_EMAIL": "shadow@literate-ai.invalid",
        "GIT_COMMITTER_NAME": "Literate AI Shadow",
        "GIT_COMMITTER_EMAIL": "shadow@literate-ai.invalid",
    }


def _validate_export_destination(dest_arg: str, upstream: Path, shadow: Path) -> Path:
    dest = Path(dest_arg).expanduser()
    if path_is_link_or_reparse(dest) or dest.exists():
        raise CliFailure(
            "shadow.destination_exists", "Export destination already exists"
        )
    if not dest.parent.is_dir() or path_is_link_or_reparse(dest.parent):
        raise CliFailure(
            "shadow.destination_invalid",
            "Export destination parent must be an existing real directory",
        )
    resolved_parent = dest.parent.resolve(strict=True)
    for forbidden in (upstream.resolve(strict=True), shadow.resolve(strict=True)):
        try:
            resolved_parent.relative_to(forbidden)
        except ValueError:
            continue
        raise CliFailure(
            "shadow.destination_invalid",
            "Export destination cannot be inside upstream or shadow repositories",
        )
    return resolved_parent / dest.name


def apply_shadow_repair_export(args: argparse.Namespace) -> dict[str, object]:
    """Inverse-map and rebase repair into an upstream checkout and rerun gates."""
    sh = _shadow_mod()
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required",
            "Repair export requires --acknowledge",
        )
    plan = plan_shadow_repair_export(args)
    if args.expect_plan != plan["plan_identity"]:
        raise CliFailure("shadow.plan_stale", "Repair export plan changed before apply")
    shadow = Path(str(plan["shadow"]))
    repair = _read_verified_record(
        shadow,
        "repairs",
        args.repair,
        "repair.json",
        "literate-ai/shadow-repair@1",
        "repair_identity",
    )
    manifest, manifest_bytes = _load_operation_manifest(args.manifest)
    if (
        "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
        != plan["manifest_identity"]
    ):
        raise CliFailure(
            "shadow.plan_stale",
            "Export manifest changed between plan and apply",
        )
    export_mapping = dict(repair.get("path_mapping") or {})
    upstream_manifest = _inverse_map_manifest_for_upstream(manifest, export_mapping)
    mapped_ops = _inverse_map_operations(
        list(repair["patch_operations"]),
        export_mapping,
    )
    upstream = Path(str(plan["upstream"]))
    original_commit = str(plan["original_commit"])
    current_target_commit = str(plan["current_target_commit"])
    requested_isolation = str(plan["requested_isolation"])
    raw_replays = getattr(args, "replays", None)
    replays = 1 if raw_replays is None else int(raw_replays)
    if not 1 <= replays <= _MAX_REPLAYS:
        raise CliFailure(
            "shadow.export_invalid", f"--replays must be between 1 and {_MAX_REPLAYS}"
        )

    destination_patch: Path | None = None
    if getattr(args, "destination", None):
        destination_patch = _validate_export_destination(
            str(args.destination), upstream, shadow
        )

    with tempfile.TemporaryDirectory(prefix="litai-shadow-export-") as temporary:
        scratch = Path(temporary).resolve()
        checkout = scratch / "upstream-checkout"
        checkout.mkdir(mode=0o700)
        sh._git(
            checkout,
            *_git_init_args(current_target_commit),
            "-q",
            str(checkout),
        )
        # Bundle target branch from upstream without modifying upstream or using
        # network/file transports.
        bundle = scratch / "upstream-export.bundle"
        target_ref = f"refs/heads/{plan['target_branch']}"
        sh._create_bounded_bundle(upstream, bundle, [target_ref])
        unbundled = _unbundle_refs(checkout, bundle)
        if unbundled.get(target_ref) != current_target_commit:
            raise CliFailure(
                "shadow.export_failed",
                "Upstream target branch changed during export",
            )
        sh._git(checkout, "update-ref", "refs/heads/target", current_target_commit)
        # Ensure original_commit is present in the fresh checkout; if it came from
        # a verified PR lane or shadow custody bundle, unbundle it safely.
        has_original = (
            sh._bounded_git(
                checkout,
                "cat-file",
                "-e",
                f"{original_commit}^{{commit}}",
                timeout=10,
                stdout_limit=1024,
                failure_code="shadow.export_failed",
                failure_message="Original commit check failed",
            ).returncode
            == 0
        )
        if not has_original and repair.get("pr_plan_identity"):
            lane_status = sh.status_shadow_pr(
                argparse.Namespace(
                    shadow=str(shadow), plan_identity=str(repair["pr_plan_identity"])
                )
            )
            lane_bundle = Path(str(lane_status["lane"])) / "source.bundle"
            _unbundle_refs(checkout, lane_bundle)
        elif not has_original:
            for candidate_bundle in _all_shadow_bundle_paths(shadow):
                _unbundle_refs(checkout, candidate_bundle)
                if (
                    sh._bounded_git(
                        checkout,
                        "cat-file",
                        "-e",
                        f"{original_commit}^{{commit}}",
                        timeout=10,
                        stdout_limit=1024,
                        failure_code="shadow.export_failed",
                        failure_message="Original commit check failed",
                    ).returncode
                    == 0
                ):
                    break

        # Validate both commit trees for symlinks/unsafe entries BEFORE Git
        # checks out any files into the temporary working tree.
        sh._pr_source_entries(checkout, original_commit)
        sh._pr_source_entries(checkout, current_target_commit)

        sh._git(checkout, "checkout", "-q", "--detach", original_commit)
        inverse_patch = {
            "schema": "literate-ai/shadow-repair-patch@1",
            "rationale": repair["rationale"],
            "modifies_tests_justification": repair.get("modifies_tests_justification"),
            "path_mapping": {},
            "operations": [
                {
                    "action": item["action"],
                    "path": item["upstream_path"],
                    "expected_base_sha256": item["expected_base_sha256"],
                    "content": item["content"],
                    "executable": item["executable"],
                }
                for item in mapped_ops
            ],
        }
        _apply_patch_to_tree(checkout, inverse_patch)
        sh._git(checkout, "add", "-f", "-A")
        sh._git(
            checkout,
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "Shadow repair candidate",
            environment=_git_export_env(),
        )
        repair_commit = sh._git(checkout, "rev-parse", "HEAD")

        conflict_files: list[str] = []
        rebased = current_target_commit != original_commit
        export_status = "clean"
        rebased_commit: str | None = repair_commit
        exported_diff = ""
        op_results: list[dict[str, object]] = []
        explicit_gaps: list[dict[str, object]] = []
        upstream_verified = False

        if rebased:
            sh._git(checkout, "checkout", "-q", "--detach", current_target_commit)
            cherry = sh._bounded_git(
                checkout,
                "-c",
                "commit.gpgsign=false",
                "cherry-pick",
                repair_commit,
                timeout=30,
                stdout_limit=64 * 1024,
                stderr_limit=64 * 1024,
                failure_code="shadow.export_failed",
                failure_message="Git three-way cherry-pick failed",
                environment=_git_export_env(),
            )
            if cherry.returncode != 0:
                unmerged = sh._git(
                    checkout,
                    "-c",
                    "core.quotePath=false",
                    "diff",
                    "--name-only",
                    "--diff-filter=U",
                )
                conflict_files = sorted(line for line in unmerged.splitlines() if line)
                sh._bounded_git(
                    checkout,
                    "cherry-pick",
                    "--abort",
                    timeout=15,
                    stdout_limit=4096,
                    failure_code="shadow.export_failed",
                    failure_message="Cherry-pick abort failed",
                )
                if conflict_files:
                    export_status = "conflict"
                    rebased_commit = None
                else:
                    raise CliFailure(
                        "shadow.export_failed",
                        "Git rebase did not produce a clean patch or merge conflict",
                    )
            else:
                rebased_commit = sh._git(checkout, "rev-parse", "HEAD")

        if export_status == "clean" and rebased_commit is not None:
            diff_res = sh._bounded_git(
                checkout,
                "diff",
                f"{current_target_commit}..{rebased_commit}",
                timeout=30,
                stdout_limit=_MAX_PATCH_BYTES,
                failure_code="shadow.export_failed",
                failure_message="Export diff exceeded bounds",
            )
            if diff_res.returncode != 0:
                raise CliFailure(
                    "shadow.export_failed", "Git diff generation failed for export"
                )
            exported_diff = diff_res.stdout.decode("utf-8", errors="replace")
            # Materialize clean non-.git tree for isolated upstream gate execution.
            verify_source = scratch / "verify-upstream-source"
            verify_entries, _ = _materialize_commit_tree(
                checkout, rebased_commit, verify_source
            )
            planned_ops, explicit_gaps = _plan_operations_for_commit(
                checkout,
                rebased_commit,
                upstream_manifest,
                requested_isolation=requested_isolation,
                default_timeout=_DEFAULT_TIMEOUT_SECONDS,
                apply_path_mapping=False,
            )
            for op in planned_ops:
                op_results.append(
                    _evaluate_operation_on_tree(
                        verify_source,
                        verify_entries,
                        op,
                        replays=replays,
                        base_tree=None,
                        check_source_immutability=True,
                    )
                )
            reproducer_result = next(
                (
                    item
                    for item in op_results
                    if item["operation_id"] == repair["operation_id"]
                ),
                None,
            )
            supported_results = [
                item for item in op_results if item["verdict"] != "gap"
            ]
            upstream_verified = bool(
                not _has_blocking_gap(explicit_gaps)
                and reproducer_result is not None
                and reproducer_result["admitted"]
                and supported_results
                and all(item["admitted"] for item in supported_results)
            )
            if destination_patch is not None and upstream_verified:
                with destination_patch.open("xb") as handle:
                    handle.write(exported_diff.encode("utf-8"))

    export_body: dict[str, object] = {
        "schema": "literate-ai/shadow-repair-export@1",
        "plan_identity": plan["plan_identity"],
        "shadow_commit": plan["shadow_commit"],
        "repair_identity": repair["repair_identity"],
        "finding_identity": repair["finding_identity"],
        "target_branch": plan["target_branch"],
        "original_commit": original_commit,
        "current_target_commit": current_target_commit,
        "rebased": rebased,
        "status": export_status,
        "conflict_files": conflict_files,
        "rebased_commit": rebased_commit,
        "requested_isolation": requested_isolation,
        "exported_diff_sha256": (
            "sha256:" + hashlib.sha256(exported_diff.encode("utf-8")).hexdigest()
            if export_status == "clean"
            else None
        ),
        "explicit_gaps": explicit_gaps,
        "complete_coverage": not explicit_gaps,
        "operations": op_results,
        "upstream_verified": upstream_verified,
        "upstream_published": False,
        "upstream_accepted": False,
    }
    export_record = _with_identity(export_body, "export_identity")
    extra = (
        {"export.patch": exported_diff.encode("utf-8")}
        if export_status == "clean"
        else {}
    )
    _publish_record(
        shadow,
        "exports",
        str(export_record["export_identity"]),
        "export.json",
        export_record,
        extra_files=extra,
    )
    return export_record


def reconcile_shadow_accept(args: argparse.Namespace) -> dict[str, object]:
    """Reconcile an accepted upstream change after ordinary shadow synchronization."""
    sh = _shadow_mod()
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required",
            "Reconciling an accepted upstream change requires --acknowledge",
        )
    shadow_state = sh.status_shadow(args)
    shadow = Path(str(shadow_state["shadow"]))
    repair = _read_verified_record(
        shadow,
        "repairs",
        args.repair,
        "repair.json",
        "literate-ai/shadow-repair@1",
        "repair_identity",
    )
    if not repair.get("shadow_verified"):
        raise CliFailure(
            "shadow.reconcile_invalid",
            "Cannot reconcile acceptance for an unverified repair",
        )
    manifest, manifest_bytes = _load_operation_manifest(args.manifest)
    manifest_id = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
    if manifest_id != repair.get("manifest_identity"):
        raise CliFailure(
            "shadow.manifest_mismatch",
            "Reconciliation manifest must match the verified shadow repair manifest",
        )
    upstream_link = _validate_upstream_link(getattr(args, "upstream_link", None))
    branch = str(args.branch)
    if branch != repair.get("branch"):
        raise CliFailure(
            "shadow.reconcile_invalid",
            "Acceptance reconciliation branch must match the repair target branch",
        )
    raw_replays = getattr(args, "replays", None)
    replays = 1 if raw_replays is None else int(raw_replays)
    if not 1 <= replays <= _MAX_REPLAYS:
        raise CliFailure(
            "shadow.reconcile_invalid",
            f"--replays must be between 1 and {_MAX_REPLAYS}",
        )
    requested_isolation = str(
        getattr(args, "require_isolation", IsolationLevel.PROCESS_LIMITED.value)
        or IsolationLevel.PROCESS_LIMITED.value
    )
    if requested_isolation not in {
        IsolationLevel.PROCESS_LIMITED.value,
        IsolationLevel.OS_SANDBOXED.value,
    }:
        raise CliFailure(
            "shadow.reconcile_invalid",
            "Unsupported isolation level; choose process-limited or os-sandboxed",
        )

    repair_mapping = dict(repair.get("path_mapping") or {})
    upstream_manifest = _inverse_map_manifest_for_upstream(manifest, repair_mapping)
    with tempfile.TemporaryDirectory(prefix="litai-shadow-accept-") as temporary:
        scratch = Path(temporary).resolve()
        target = _resolve_target_from_shadow(
            shadow_state,
            branch=branch,
            pr_plan=None,
            scratch=scratch,
        )
        merged_commit = str(target["head_commit"])
        anchor_commit = (
            str(repair["head_commit"])
            if repair.get("target_kind") == "branch"
            else str(repair["base_commit"])
        )
        if merged_commit == anchor_commit:
            raise CliFailure(
                "shadow.reconcile_not_synced",
                "Synchronized shadow branch has not advanced past the failing commit",
            )
        repo = Path(target["repository"])
        ancestry = sh._bounded_git(
            repo,
            "merge-base",
            "--is-ancestor",
            anchor_commit,
            merged_commit,
            timeout=10,
            stdout_limit=4096,
            failure_code="shadow.reconcile_invalid",
            failure_message="Ancestry verification failed",
        )
        if ancestry.returncode != 0:
            raise CliFailure(
                "shadow.reconcile_invalid",
                "Synchronized commit does not descend from the failing commit",
            )
        synced_source = scratch / "synced-source"
        synced_entries, synced_inventory = _materialize_commit_tree(
            repo, merged_commit, synced_source
        )
        mapped_ops = _inverse_map_operations(
            list(repair["patch_operations"]),
            repair_mapping,
        )
        exact_match = True
        for item in mapped_ops:
            target_file = _assert_no_link_ancestors(
                synced_source, str(item["upstream_path"]), "shadow.custody_invalid"
            )
            if item["action"] == "delete":
                if target_file.exists():
                    exact_match = False
            else:
                expected_sha = (
                    "sha256:"
                    + hashlib.sha256(str(item["content"]).encode("utf-8")).hexdigest()
                )
                if not target_file.is_file():
                    exact_match = False
                else:
                    actual_sha = (
                        "sha256:" + hashlib.sha256(target_file.read_bytes()).hexdigest()
                    )
                    if actual_sha != expected_sha:
                        exact_match = False

        planned_ops, explicit_gaps = _plan_operations_for_commit(
            repo,
            merged_commit,
            upstream_manifest,
            requested_isolation=requested_isolation,
            default_timeout=_DEFAULT_TIMEOUT_SECONDS,
            apply_path_mapping=False,
        )
        op_results = []
        for op in planned_ops:
            op_results.append(
                _evaluate_operation_on_tree(
                    synced_source,
                    synced_entries,
                    op,
                    replays=replays,
                    base_tree=None,
                    check_source_immutability=True,
                )
            )

    reproducer_result = next(
        (item for item in op_results if item["operation_id"] == repair["operation_id"]),
        None,
    )
    supported_results = [item for item in op_results if item["verdict"] != "gap"]
    verified_resolved = bool(
        not _has_blocking_gap(explicit_gaps)
        and reproducer_result is not None
        and reproducer_result["admitted"]
        and supported_results
        and all(item["admitted"] for item in supported_results)
    )
    if not verified_resolved:
        raise CliFailure(
            "shadow.reconcile_defect_still_present",
            "Synchronized upstream branch did not pass mapped verification; "
            "refusal prevents unearned acceptance",
        )

    reconciliation_body: dict[str, object] = {
        "schema": "literate-ai/shadow-reconciliation@1",
        "disposition": "accepted",
        "shadow_commit": shadow_state["shadow_commit"],
        "source_bundle_identity": shadow_state["source_bundle_identity"],
        "finding_identity": repair["finding_identity"],
        "repair_identity": repair["repair_identity"],
        "branch": branch,
        "merged_commit": merged_commit,
        "synced_inventory_identity": synced_inventory,
        "merge_kind": "exact" if exact_match else "squash_or_adapted",
        "manifest_identity": manifest_id,
        "requested_isolation": requested_isolation,
        "explicit_gaps": explicit_gaps,
        "complete_coverage": not explicit_gaps,
        "operations": op_results,
        "duplicate_application_prevented": True,
        "finding_dismissed": True,
        "local_divergence": False,
        "upstream_link": upstream_link,
        "rationale": (
            "Verified accepted upstream commit via content inspection and "
            "fresh mapped execution"
        ),
    }
    record = _with_identity(reconciliation_body, "reconciliation_identity")
    _publish_record(
        shadow,
        "reconciliations",
        str(record["reconciliation_identity"]),
        "reconciliation.json",
        record,
    )
    return record


def reconcile_shadow_reject(args: argparse.Namespace) -> dict[str, object]:
    """Retain a rejected upstream outcome and contest invalid green claims."""
    sh = _shadow_mod()
    if not args.acknowledge:
        raise CliFailure(
            "shadow.acknowledgement_required",
            "Recording an upstream rejection requires --acknowledge",
        )
    shadow_state = sh.status_shadow(args)
    shadow = Path(str(shadow_state["shadow"]))
    finding = _read_verified_record(
        shadow,
        "findings",
        args.finding,
        "finding.json",
        "literate-ai/shadow-finding@1",
        "finding_identity",
    )
    attempt = _read_verified_record(
        shadow,
        "attempts",
        str(finding["attempt_identity"]),
        "attempt.json",
        "literate-ai/shadow-qualify-attempt@1",
        "attempt_identity",
    )
    rationale = str(args.rationale or "").strip()
    if not 1 <= len(rationale) <= 4096:
        raise CliFailure(
            "shadow.reconcile_invalid",
            "Rejection requires a non-empty bounded --rationale",
        )
    upstream_link = _validate_upstream_link(getattr(args, "upstream_link", None))
    upstream_ref = _validate_upstream_ref(getattr(args, "upstream_ref", None))
    requested_isolation = str(
        getattr(args, "require_isolation", IsolationLevel.PROCESS_LIMITED.value)
        or IsolationLevel.PROCESS_LIMITED.value
    )
    if requested_isolation not in {
        IsolationLevel.PROCESS_LIMITED.value,
        IsolationLevel.OS_SANDBOXED.value,
    }:
        raise CliFailure(
            "shadow.reconcile_invalid",
            "Unsupported isolation level; choose process-limited or os-sandboxed",
        )
    repair_identity = getattr(args, "repair", None)
    patch_identity = None
    if repair_identity is not None:
        repair = _read_verified_record(
            shadow,
            "repairs",
            repair_identity,
            "repair.json",
            "literate-ai/shadow-repair@1",
            "repair_identity",
        )
        if repair["finding_identity"] != finding["finding_identity"]:
            raise CliFailure(
                "shadow.reconcile_invalid",
                "Specified repair does not belong to this finding",
            )
        patch_identity = repair["patch_identity"]

    claims_green = bool(getattr(args, "upstream_claims_green", False))
    comparison: dict[str, object] | None = None
    disposition = "rejected"
    finding_dismissed = False
    green_claim_verdict: str | None = None

    if claims_green:
        if not getattr(args, "manifest", None) or not getattr(
            args, "upstream_test_manifest", None
        ):
            raise CliFailure(
                "shadow.reconcile_invalid",
                "--upstream-claims-green requires --manifest and "
                "--upstream-test-manifest",
            )
        shadow_manifest, shadow_manifest_bytes = _load_operation_manifest(args.manifest)
        shadow_manifest_id = (
            "sha256:" + hashlib.sha256(shadow_manifest_bytes).hexdigest()
        )
        if shadow_manifest_id != attempt.get("manifest_identity"):
            raise CliFailure(
                "shadow.manifest_mismatch",
                "Shadow manifest must match the original finding attempt manifest",
            )
        upstream_manifest, upstream_manifest_bytes = _load_operation_manifest(
            args.upstream_test_manifest
        )
        branch = getattr(args, "branch", None)
        if branch is not None and branch != finding.get("branch"):
            raise CliFailure(
                "shadow.reconcile_invalid",
                "Cannot dismiss or contest a finding using evidence from a different "
                "branch",
            )
        pr_plan = None if branch else finding.get("pr_plan_identity")
        if branch is None and pr_plan is None:
            branch = str(finding["branch"])
        shadow_mapping = dict(attempt.get("path_mapping") or {})
        with tempfile.TemporaryDirectory(prefix="litai-shadow-reject-") as temporary:
            scratch = Path(temporary).resolve()
            target = _resolve_target_from_shadow(
                shadow_state,
                branch=branch,
                pr_plan=pr_plan,
                scratch=scratch,
            )
            repo = Path(target["repository"])
            commit = str(target["head_commit"])
            if branch is not None:
                anchor = (
                    str(finding["head_commit"])
                    if finding.get("target_kind") == "branch"
                    else str(finding["base_commit"])
                )
                ancestry = sh._bounded_git(
                    repo,
                    "merge-base",
                    "--is-ancestor",
                    anchor,
                    commit,
                    timeout=10,
                    stdout_limit=4096,
                    failure_code="shadow.reconcile_invalid",
                    failure_message="Ancestry verification failed",
                )
                if ancestry.returncode != 0:
                    raise CliFailure(
                        "shadow.reconcile_invalid",
                        "Compared commit does not descend from the finding commit",
                    )
            upstream_source = scratch / "claimed-green-upstream"
            up_entries, inventory = _materialize_commit_tree(
                repo, commit, upstream_source
            )
            shadow_source = scratch / "claimed-green-shadow"
            sh_entries, _ = _materialize_commit_tree(
                repo, commit, shadow_source, path_mapping=shadow_mapping
            )

            up_planned, up_gaps = _plan_operations_for_commit(
                repo,
                commit,
                upstream_manifest,
                requested_isolation=requested_isolation,
                default_timeout=_DEFAULT_TIMEOUT_SECONDS,
                apply_path_mapping=False,
            )
            up_results = [
                _evaluate_operation_on_tree(
                    upstream_source,
                    up_entries,
                    op,
                    replays=1,
                    base_tree=None,
                    check_source_immutability=True,
                )
                for op in up_planned
            ]
            sh_planned, sh_gaps = _plan_operations_for_commit(
                repo,
                commit,
                shadow_manifest,
                requested_isolation=requested_isolation,
                default_timeout=_DEFAULT_TIMEOUT_SECONDS,
            )
            sh_results = [
                _evaluate_operation_on_tree(
                    shadow_source,
                    sh_entries,
                    op,
                    replays=1,
                    base_tree=None,
                    check_source_immutability=True,
                )
                for op in sh_planned
            ]

        upstream_valid_green = bool(
            up_results and not up_gaps and all(item["admitted"] for item in up_results)
        )
        shadow_reproducer = next(
            (
                item
                for item in sh_results
                if item["operation_id"] == finding["operation_id"]
            ),
            None,
        )
        shadow_resolved = bool(
            shadow_reproducer is not None
            and shadow_reproducer["admitted"]
            and not sh_gaps
            and all(item["admitted"] for item in sh_results)
        )
        if upstream_valid_green and shadow_resolved:
            green_claim_verdict = "verified_resolved"
            disposition = "superseded_by_upstream"
            finding_dismissed = True
        else:
            green_claim_verdict = "refused_incomplete_or_invalid"
            disposition = "rejected_contested_green"
            finding_dismissed = False
        comparison = {
            "compared_commit": commit,
            "inventory_identity": inventory,
            "upstream_manifest_identity": "sha256:"
            + hashlib.sha256(upstream_manifest_bytes).hexdigest(),
            "shadow_manifest_identity": shadow_manifest_id,
            "upstream_valid_green": upstream_valid_green,
            "shadow_resolved": shadow_resolved,
            "green_claim_verdict": green_claim_verdict,
            "upstream_results": up_results,
            "shadow_results": sh_results,
        }

    reconciliation_body: dict[str, object] = {
        "schema": "literate-ai/shadow-reconciliation@1",
        "disposition": disposition,
        "shadow_commit": shadow_state["shadow_commit"],
        "source_bundle_identity": shadow_state["source_bundle_identity"],
        "finding_identity": finding["finding_identity"],
        "repair_identity": repair_identity,
        "patch_identity": patch_identity,
        "branch": finding["branch"],
        "base_commit": finding["base_commit"],
        "head_commit": finding["head_commit"],
        "upstream_ref": upstream_ref,
        "upstream_link": upstream_link,
        "rationale": rationale,
        "requested_isolation": requested_isolation,
        "upstream_claims_green": claims_green,
        "green_claim_verdict": green_claim_verdict,
        "green_comparison": comparison,
        "duplicate_repair_suppressed": True,
        "finding_dismissed": finding_dismissed,
        "local_divergence": bool(getattr(args, "retain_shadow_divergence", False)),
    }
    record = _with_identity(reconciliation_body, "reconciliation_identity")
    _publish_record(
        shadow,
        "reconciliations",
        str(record["reconciliation_identity"]),
        "reconciliation.json",
        record,
    )
    return record


def read_lifecycle_summary(shadow: Path) -> dict[str, object]:
    """Read-only verified summary of shadow PR lanes and lifecycle buckets."""
    sh = _shadow_mod()
    current_shadow_head = sh._git(shadow, "rev-parse", "HEAD")
    pr_lanes_dir = _shadow_bucket(shadow, "pr-lanes", create=False)
    pr_lane_ids: list[str] = []
    if pr_lanes_dir.exists():
        lane_entries = sorted(pr_lanes_dir.iterdir())
        if len(lane_entries) > _MAX_RECORDS_PER_BUCKET:
            raise CliFailure(
                "shadow.custody_invalid", "Shadow pr-lanes count exceeds bound"
            )
        for item in lane_entries:
            if (
                item.name.startswith(".pr-lane-")
                and not path_is_link_or_reparse(item)
                and item.is_dir()
            ):
                continue
            if (
                not re.fullmatch(r"[0-9a-f]{64}", item.name)
                or path_is_link_or_reparse(item)
                or not item.is_dir()
            ):
                raise CliFailure(
                    "shadow.custody_invalid", "Shadow pr-lanes contains unsafe entry"
                )
            pr_lane_ids.append(f"sha256:{item.name}")

    attempts = _list_verified_records(
        shadow,
        "attempts",
        "attempt.json",
        "literate-ai/shadow-qualify-attempt@1",
        "attempt_identity",
    )
    findings = _list_verified_records(
        shadow,
        "findings",
        "finding.json",
        "literate-ai/shadow-finding@1",
        "finding_identity",
    )
    repairs = _list_verified_records(
        shadow,
        "repairs",
        "repair.json",
        "literate-ai/shadow-repair@1",
        "repair_identity",
    )
    exports = _list_verified_records(
        shadow,
        "exports",
        "export.json",
        "literate-ai/shadow-repair-export@1",
        "export_identity",
    )
    reconciliations = _list_verified_records(
        shadow,
        "reconciliations",
        "reconciliation.json",
        "literate-ai/shadow-reconciliation@1",
        "reconciliation_identity",
    )

    reconciled_by_finding: dict[str, list[str]] = {}
    disposition_counts: dict[str, int] = {}
    divergences = 0
    for rec in reconciliations:
        disp = str(rec["disposition"])
        disposition_counts[disp] = disposition_counts.get(disp, 0) + 1
        fid = str(rec["finding_identity"])
        reconciled_by_finding.setdefault(fid, []).append(disp)
        if rec.get("local_divergence"):
            divergences += 1

    causal_counts: dict[str, int] = {}
    open_findings = 0
    for finding in findings:
        cc = str(finding.get("causal_class"))
        causal_counts[cc] = causal_counts.get(cc, 0) + 1
        disps = reconciled_by_finding.get(str(finding["finding_identity"]), [])
        if "accepted" not in disps and "superseded_by_upstream" not in disps:
            open_findings += 1

    return {
        "schema": "literate-ai/shadow-lifecycle-summary@1",
        "pr_lanes": {"count": len(pr_lane_ids), "identities": pr_lane_ids},
        "attempts": {
            "count": len(attempts),
            "admitted_green": sum(
                1 for item in attempts if item.get("verdict") == "admitted_green"
            ),
            "current_head_admitted_green": sum(
                1
                for item in attempts
                if item.get("verdict") == "admitted_green"
                and item.get("snapshot_current") is True
                and item.get("shadow_commit") == current_shadow_head
            ),
            "partial_supported_only": sum(
                1
                for item in attempts
                if item.get("verdict") == "partial_supported_only"
            ),
            "failed": sum(1 for item in attempts if item.get("verdict") == "failed"),
            "uncertain": sum(
                1 for item in attempts if item.get("verdict") == "uncertain"
            ),
            "identities": [str(item["attempt_identity"]) for item in attempts],
        },
        "findings": {
            "count": len(findings),
            "open": open_findings,
            "by_causal_class": causal_counts,
            "identities": [str(item["finding_identity"]) for item in findings],
        },
        "repairs": {
            "count": len(repairs),
            "shadow_verified": sum(
                1 for item in repairs if item.get("shadow_verified")
            ),
            "identities": [str(item["repair_identity"]) for item in repairs],
        },
        "exports": {
            "count": len(exports),
            "upstream_verified": sum(
                1 for item in exports if item.get("upstream_verified")
            ),
            "conflicts": sum(1 for item in exports if item.get("status") == "conflict"),
            "identities": [str(item["export_identity"]) for item in exports],
        },
        "reconciliations": {
            "count": len(reconciliations),
            "by_disposition": disposition_counts,
            "local_divergences": divergences,
            "identities": [
                str(item["reconciliation_identity"]) for item in reconciliations
            ],
        },
        "live_admission_restored": False,
    }


def shadow_lifecycle_from_args(args: argparse.Namespace) -> dict[str, object]:
    """Dispatch parsed ``litai shadow qualify|repair|reconcile`` subcommands."""
    if args.shadow_command == "qualify":
        if args.qualify_command == "apply":
            return apply_shadow_qualify(args)
        return plan_shadow_qualify(args)
    if args.shadow_command == "repair":
        if args.repair_command == "apply":
            return apply_shadow_repair(args)
        if args.repair_command == "export-plan":
            return plan_shadow_repair_export(args)
        if args.repair_command == "export":
            return apply_shadow_repair_export(args)
        return plan_shadow_repair(args)
    if args.shadow_command == "reconcile":
        if args.reconcile_command == "reject":
            return reconcile_shadow_reject(args)
        return reconcile_shadow_accept(args)
    raise CliFailure("shadow.command_invalid", "Unknown shadow lifecycle subcommand")


__all__ = [
    "add_shadow_lifecycle_parsers",
    "apply_shadow_qualify",
    "apply_shadow_repair",
    "apply_shadow_repair_export",
    "plan_shadow_qualify",
    "plan_shadow_repair",
    "plan_shadow_repair_export",
    "read_lifecycle_summary",
    "reconcile_shadow_accept",
    "reconcile_shadow_reject",
    "shadow_lifecycle_from_args",
]
