"""Cryptographic patch-equivalence qualification lane reuse (ADR 0085).

A verified qualification lane verdict may carry across a clean rebase ONLY when
all four cryptographic invariants hold simultaneously:

1. Normalized ``git patch-id --stable`` (plus touched paths and file mode/status
   digest) of the candidate commit range matches the previously verified range;
2. Built artifact SHA-256 digests match byte-for-byte;
3. Base-dependency closure — touched input blobs on base, direct callers and
   dependents, dependency manifests/lockfiles, tracked and runtime toolchain
   identities, and lifecycle driver / test runner TCB pins — is unchanged
   between the prior base commit and the rebased base commit on the same lineage;
4. Qualification lane definition, target platform, policy identity, security-gate
   policy, and required test-receipt tier are unchanged and the prior verdict is
   recorded, passed, tamper-free, and non-expired.

Any mismatch, ambiguity, missing evidence, or drift fails closed and forces
fresh execution of every affected lane.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from literate_ai.adapters.project_tracker import _git_environment
from literate_ai.contracts import canonical_identity

PATCH_EQUIVALENCE_SNAPSHOT_SCHEMA = "literate-ai/qualification-patch-snapshot@1"
PATCH_EQUIVALENCE_VERDICT_SCHEMA = "literate-ai/qualification-lane-verdict@1"
PATCH_EQUIVALENCE_DECISION_SCHEMA = "literate-ai/qualification-reuse-decision@1"

_GIT_TIMEOUT_SECONDS = 60
_COMMIT_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_PATCH_ID = re.compile(r"^git-patch-id-stable:(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_SHA256_URI = re.compile(r"^sha256:[0-9a-f]{64}$")
_RECEIPT_TIERS = frozenset({"tier-1", "tier-2", "tier-3"})

_DEPENDENCY_FILENAMES = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "requirements.txt",
        "requirements-dev.txt",
        "setup.cfg",
        "setup.py",
        "package.json",
        "package-lock.json",
        "Cargo.toml",
        "Cargo.lock",
        "MODULE.bazel",
        "MODULE.bazel.lock",
        "mix.exs",
        "mix.lock",
        "go.mod",
        "go.sum",
    }
)

_TOOLCHAIN_FILENAMES = frozenset(
    {
        ".bazelversion",
        ".python-version",
        ".nvmrc",
        "rust-toolchain.toml",
        "Makefile",
        "toolchain.cdx.json",
        "host-toolchain.cdx.json",
    }
)

_TOOLCHAIN_EXACT_PATHS = frozenset(
    {
        ".github/ci-matrix.json",
        "scripts/select_ci_profile.py",
    }
)


class PatchReuseError(ValueError):
    """Raised when patch-equivalence inputs or Git state cannot be verified."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _git_bytes(
    root: Path,
    *arguments: str,
    stdin_bytes: bytes | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    try:
        completed = subprocess.run(
            ("git", "-C", str(root), *arguments),
            input=stdin_bytes,
            env=_git_environment(),
            check=False,
            capture_output=True,
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PatchReuseError(
            "release.patch_reuse_git_unavailable",
            f"Git invocation failed for {' '.join(arguments[:3])}",
        ) from exc
    if check and completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[:256]
        raise PatchReuseError(
            "release.patch_reuse_git_failed",
            f"git {' '.join(arguments[:3])} failed: {detail or completed.returncode}",
        )
    return completed


def _resolve_commit(root: Path, ref: str) -> str:
    if not isinstance(ref, str) or not ref.strip() or ref != ref.strip():
        raise PatchReuseError(
            "release.patch_reuse_invalid_ref", "commit reference must be non-empty"
        )
    completed = _git_bytes(root, "rev-parse", "--verify", f"{ref}^{{commit}}")
    sha = completed.stdout.decode("utf-8", errors="strict").strip()
    if _COMMIT_SHA.fullmatch(sha) is None:
        raise PatchReuseError(
            "release.patch_reuse_invalid_ref", f"unrecognized commit SHA for {ref!r}"
        )
    return sha


def _is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    completed = _git_bytes(
        root, "merge-base", "--is-ancestor", ancestor, descendant, check=False
    )
    return completed.returncode == 0


def _require_sha256_uri(value: object, label: str) -> str:
    if not isinstance(value, str) or _SHA256_URI.fullmatch(value) is None:
        raise PatchReuseError(
            "release.patch_reuse_invalid_digest",
            f"{label} must be a canonical sha256:<64-hex> digest",
        )
    return value


def _parse_utc_timestamp(value: object, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise PatchReuseError(
            "release.patch_reuse_invalid_timestamp",
            f"{label} must be an ISO-8601 UTC timestamp",
        )
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise PatchReuseError(
            "release.patch_reuse_invalid_timestamp",
            f"{label} is not a valid ISO-8601 timestamp",
        ) from exc
    if parsed.tzinfo is None:
        raise PatchReuseError(
            "release.patch_reuse_invalid_timestamp",
            f"{label} must include an explicit UTC timezone offset",
        )
    return parsed.astimezone(UTC)


def compute_candidate_patch_id(
    root: Path,
    *,
    base_revision: str,
    head_revision: str,
) -> tuple[str, str, str, tuple[str, ...], str]:
    """Compute normalized ``git patch-id --stable`` for base..head.

    Returns ``(base_sha, head_sha, patch_id, touched_paths, mode_status_digest)``.
    Fails closed if ``base_revision`` is not a strict ancestor of ``head_revision``
    or if the patch range is empty.
    """
    base_sha = _resolve_commit(root, base_revision)
    head_sha = _resolve_commit(root, head_revision)
    if base_sha == head_sha:
        raise PatchReuseError(
            "release.patch_reuse_empty_patch",
            "candidate base and head revisions are identical; no patch exists",
        )
    if not _is_ancestor(root, base_sha, head_sha):
        raise PatchReuseError(
            "release.patch_reuse_wrong_base",
            f"base revision {base_sha} is not an ancestor of candidate {head_sha}",
        )
    diff_completed = _git_bytes(
        root,
        "diff",
        "--binary",
        "--full-index",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        f"{base_sha}..{head_sha}",
    )
    if not diff_completed.stdout:
        raise PatchReuseError(
            "release.patch_reuse_empty_patch",
            "candidate range produces an empty diff",
        )
    patch_id_completed = _git_bytes(
        root,
        "patch-id",
        "--stable",
        stdin_bytes=diff_completed.stdout,
    )
    first_line = (
        patch_id_completed.stdout.decode("utf-8", errors="strict").strip().splitlines()
    )
    if not first_line:
        raise PatchReuseError(
            "release.patch_reuse_empty_patch",
            "git patch-id --stable returned no patch digest",
        )
    raw_patch_id = first_line[0].split()[0]
    if _COMMIT_SHA.fullmatch(raw_patch_id) is None:
        raise PatchReuseError(
            "release.patch_reuse_invalid_digest",
            f"git patch-id --stable returned invalid digest {raw_patch_id!r}",
        )
    patch_id = f"git-patch-id-stable:{raw_patch_id}"

    names_completed = _git_bytes(
        root,
        "diff",
        "--name-only",
        "--no-renames",
        f"{base_sha}..{head_sha}",
    )
    touched_paths = tuple(
        sorted(
            {
                line.strip()
                for line in names_completed.stdout.decode(
                    "utf-8", errors="strict"
                ).splitlines()
                if line.strip()
            }
        )
    )
    if not touched_paths:
        raise PatchReuseError(
            "release.patch_reuse_empty_patch",
            "candidate range touches no tracked paths",
        )

    raw_completed = _git_bytes(
        root,
        "diff",
        "--raw",
        "--no-renames",
        f"{base_sha}..{head_sha}",
    )
    mode_entries: list[list[str]] = []
    for line in raw_completed.stdout.decode("utf-8", errors="strict").splitlines():
        if not line.startswith(":"):
            continue
        meta, separator, rel_path = line[1:].partition("\t")
        if not separator:
            continue
        parts = meta.split()
        if len(parts) < 5:
            continue
        mode_old, mode_new, _oid_old, _oid_new, status = parts[:5]
        mode_entries.append([mode_old, mode_new, status, rel_path])
    mode_entries.sort(key=lambda item: item[3])
    mode_status_digest = canonical_identity(mode_entries).uri
    return base_sha, head_sha, patch_id, touched_paths, mode_status_digest


def compute_artifact_digests(artifacts: Mapping[str, Path]) -> dict[str, str]:
    """Hash built release artifacts byte-for-byte with SHA-256.

    Fails closed on an empty mapping, missing files, directories, or symlinks.
    """
    if not artifacts:
        raise PatchReuseError(
            "release.patch_reuse_artifacts_missing",
            "built artifact mapping must be non-empty",
        )
    digests: dict[str, str] = {}
    for role in sorted(artifacts):
        if not isinstance(role, str) or not role.strip() or role != role.strip():
            raise PatchReuseError(
                "release.patch_reuse_artifacts_invalid",
                "artifact roles must be non-empty trimmed strings",
            )
        artifact_path = Path(artifacts[role])
        if artifact_path.is_symlink() or not artifact_path.is_file():
            raise PatchReuseError(
                "release.patch_reuse_artifacts_missing",
                f"artifact {role!r} is missing, a symlink, or not a regular file",
            )
        hasher = hashlib.sha256()
        with artifact_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
        digests[role] = f"sha256:{hasher.hexdigest()}"
    return digests


def _tree_blob_map(root: Path, commit_sha: str) -> dict[str, str]:
    """Return ``{posix_path: blob_oid}`` for every blob at ``commit_sha``."""
    completed = _git_bytes(root, "ls-tree", "-r", "--full-tree", commit_sha)
    blobs: dict[str, str] = {}
    for line in completed.stdout.decode("utf-8", errors="strict").splitlines():
        header, separator, rel_path = line.partition("\t")
        if not separator:
            continue
        parts = header.split()
        if len(parts) == 3 and parts[1] == "blob":
            blobs[rel_path] = parts[2]
    return blobs


def _module_names_for_python_path(rel_path: str) -> set[str]:
    if not rel_path.endswith(".py"):
        return set()
    normalized = rel_path[:-3]
    if normalized.endswith("/__init__"):
        normalized = normalized[: -len("/__init__")]
    candidates = {normalized}
    if normalized.startswith("src/"):
        candidates.add(normalized[4:])
    names: set[str] = set()
    for item in candidates:
        dotted = item.replace("/", ".").strip(".")
        if dotted:
            names.add(dotted)
    return names


def _imports_target_modules(source_text: str, target_modules: set[str]) -> bool:
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if any(
                    name == target
                    or name.startswith(target + ".")
                    or target.startswith(name + ".")
                    for target in target_modules
                ):
                    return True
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module and any(
                module == target
                or module.startswith(target + ".")
                or target.startswith(module + ".")
                for target in target_modules
            ):
                return True
            for alias in node.names:
                combined = f"{module}.{alias.name}" if module else alias.name
                if any(
                    combined == target or combined.startswith(target + ".")
                    for target in target_modules
                ):
                    return True
    return False


def discover_direct_callers(
    root: Path,
    *,
    base_revision: str,
    touched_paths: Sequence[str],
    tree_blobs: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Discover Python files at ``base_revision`` directly importing touched modules."""
    base_sha = _resolve_commit(root, base_revision)
    touched_set = set(touched_paths)
    target_modules: set[str] = set()
    for rel_path in touched_paths:
        target_modules.update(_module_names_for_python_path(rel_path))
    if not target_modules:
        return ()
    leaf_tokens = {
        name.rsplit(".", 1)[-1].encode("utf-8")
        for name in target_modules
        if name.rsplit(".", 1)[-1]
    }
    blobs = (
        dict(tree_blobs) if tree_blobs is not None else _tree_blob_map(root, base_sha)
    )
    callers: list[str] = []
    for rel_path in sorted(blobs):
        if rel_path in touched_set or not rel_path.endswith(".py"):
            continue
        completed = _git_bytes(root, "cat-file", "blob", blobs[rel_path])
        raw = completed.stdout
        if not any(token in raw for token in leaf_tokens):
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if _imports_target_modules(text, target_modules):
            callers.append(rel_path)
    return tuple(callers)


def _extract_tcb_pins_at_commit(
    root: Path,
    blobs: Mapping[str, str],
    explicit_tcb_pin_identity: str | None,
) -> str:
    payload: dict[str, object] = {}
    for candidate_path in ("literate.project.json", "litai/literate.project.json"):
        blob_oid = blobs.get(candidate_path)
        if blob_oid is None:
            continue
        raw = _git_bytes(root, "cat-file", "blob", blob_oid).stdout
        try:
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PatchReuseError(
                "release.patch_reuse_tcb_invalid",
                f"{candidate_path} at base commit is not valid JSON",
            ) from exc
        if not isinstance(document, dict):
            continue
        driver = document.get("lifecycle_driver")
        receipt_policy = document.get("test_receipt_policy")
        payload[candidate_path] = {
            "lifecycle_driver_identity": (
                driver.get("implementation_identity")
                if isinstance(driver, dict)
                else None
            ),
            "test_runner_identity": (
                receipt_policy.get("runner_identity")
                if isinstance(receipt_policy, dict)
                else None
            ),
        }
    if explicit_tcb_pin_identity is not None:
        payload["explicit"] = _require_sha256_uri(
            explicit_tcb_pin_identity, "tcb_pin_identity"
        )
    return canonical_identity(payload).uri


def _is_dependency_path(rel_path: str) -> bool:
    name = os.path.basename(rel_path)
    if name in _DEPENDENCY_FILENAMES:
        return True
    return name.startswith("requirements") and name.endswith(".txt")


def _is_toolchain_path(rel_path: str) -> bool:
    if rel_path in _TOOLCHAIN_EXACT_PATHS:
        return True
    name = os.path.basename(rel_path)
    return name in _TOOLCHAIN_FILENAMES


@dataclass(frozen=True, slots=True)
class BaseClosureDigest:
    """Cryptographic digest of every base-commit input that could affect a lane."""

    base_revision: str
    touched_inputs_identity: str
    callers: tuple[str, ...]
    callers_identity: str
    dependencies_identity: str
    toolchain_files_identity: str
    toolchain_identity: str
    tcb_pin_identity: str
    closure_identity: str

    def to_dict(self) -> dict[str, object]:
        return {
            "base_revision": self.base_revision,
            "touched_inputs_identity": self.touched_inputs_identity,
            "callers": list(self.callers),
            "callers_identity": self.callers_identity,
            "dependencies_identity": self.dependencies_identity,
            "toolchain_files_identity": self.toolchain_files_identity,
            "toolchain_identity": self.toolchain_identity,
            "tcb_pin_identity": self.tcb_pin_identity,
            "closure_identity": self.closure_identity,
        }

    @classmethod
    def from_dict(cls, value: object) -> BaseClosureDigest:
        if not isinstance(value, Mapping):
            raise PatchReuseError(
                "release.patch_reuse_invalid_record", "base closure must be an object"
            )
        expected = {
            "base_revision",
            "touched_inputs_identity",
            "callers",
            "callers_identity",
            "dependencies_identity",
            "toolchain_files_identity",
            "toolchain_identity",
            "tcb_pin_identity",
            "closure_identity",
        }
        if set(value) != expected:
            raise PatchReuseError(
                "release.patch_reuse_invalid_record",
                "base closure has missing or unknown fields",
            )
        base_rev = value["base_revision"]
        if not isinstance(base_rev, str) or _COMMIT_SHA.fullmatch(base_rev) is None:
            raise PatchReuseError(
                "release.patch_reuse_invalid_record", "invalid base_revision"
            )
        callers_raw = value["callers"]
        if not isinstance(callers_raw, list) or any(
            not isinstance(item, str) or not item for item in callers_raw
        ):
            raise PatchReuseError(
                "release.patch_reuse_invalid_record", "invalid callers list"
            )
        callers = tuple(callers_raw)
        touched_id = _require_sha256_uri(
            value["touched_inputs_identity"], "touched_inputs_identity"
        )
        callers_id = _require_sha256_uri(value["callers_identity"], "callers_identity")
        deps_id = _require_sha256_uri(
            value["dependencies_identity"], "dependencies_identity"
        )
        tc_files_id = _require_sha256_uri(
            value["toolchain_files_identity"], "toolchain_files_identity"
        )
        tc_id = _require_sha256_uri(value["toolchain_identity"], "toolchain_identity")
        tcb_id = _require_sha256_uri(value["tcb_pin_identity"], "tcb_pin_identity")
        closure_id = _require_sha256_uri(value["closure_identity"], "closure_identity")
        expected_closure = canonical_identity(
            {
                "touched_inputs_identity": touched_id,
                "callers_identity": callers_id,
                "dependencies_identity": deps_id,
                "toolchain_files_identity": tc_files_id,
                "toolchain_identity": tc_id,
                "tcb_pin_identity": tcb_id,
            }
        ).uri
        if closure_id != expected_closure:
            raise PatchReuseError(
                "release.patch_reuse_identity_mismatch",
                "base closure identity mismatch",
            )
        return cls(
            base_revision=base_rev,
            touched_inputs_identity=touched_id,
            callers=callers,
            callers_identity=callers_id,
            dependencies_identity=deps_id,
            toolchain_files_identity=tc_files_id,
            toolchain_identity=tc_id,
            tcb_pin_identity=tcb_id,
            closure_identity=closure_id,
        )


def capture_base_dependency_closure(
    root: Path,
    *,
    base_revision: str,
    touched_paths: Sequence[str],
    toolchain_identity: str,
    caller_paths: Sequence[str] = (),
    extra_dependency_paths: Sequence[str] = (),
    extra_toolchain_paths: Sequence[str] = (),
    dependency_path_filter: Callable[[str], bool] | None = None,
    tcb_pin_identity: str | None = None,
) -> BaseClosureDigest:
    """Capture cryptographic base-dependency and toolchain closure at base_revision."""
    base_sha = _resolve_commit(root, base_revision)
    runtime_toolchain = _require_sha256_uri(toolchain_identity, "toolchain_identity")
    blobs = _tree_blob_map(root, base_sha)

    touched_blobs = {
        path: blobs.get(path, "ABSENT") for path in sorted(set(touched_paths))
    }
    discovered_callers = discover_direct_callers(
        root,
        base_revision=base_sha,
        touched_paths=touched_paths,
        tree_blobs=blobs,
    )
    all_callers = tuple(sorted(set(discovered_callers) | set(caller_paths)))
    caller_blobs = {path: blobs.get(path, "ABSENT") for path in all_callers}

    inferred_paths = (
        blobs
        if dependency_path_filter is None
        else {path for path in blobs if dependency_path_filter(path)}
    )
    dep_paths = sorted(
        {path for path in inferred_paths if _is_dependency_path(path)}
        | set(extra_dependency_paths)
    )
    dep_blobs = {path: blobs.get(path, "ABSENT") for path in dep_paths}

    toolchain_paths = sorted(
        {path for path in inferred_paths if _is_toolchain_path(path)}
        | set(extra_toolchain_paths)
    )
    toolchain_blobs = {path: blobs.get(path, "ABSENT") for path in toolchain_paths}

    touched_inputs_id = canonical_identity(touched_blobs).uri
    callers_id = canonical_identity(caller_blobs).uri
    dependencies_id = canonical_identity(dep_blobs).uri
    toolchain_files_id = canonical_identity(toolchain_blobs).uri
    tcb_id = _extract_tcb_pins_at_commit(root, blobs, tcb_pin_identity)
    closure_id = canonical_identity(
        {
            "touched_inputs_identity": touched_inputs_id,
            "callers_identity": callers_id,
            "dependencies_identity": dependencies_id,
            "toolchain_files_identity": toolchain_files_id,
            "toolchain_identity": runtime_toolchain,
            "tcb_pin_identity": tcb_id,
        }
    ).uri
    return BaseClosureDigest(
        base_revision=base_sha,
        touched_inputs_identity=touched_inputs_id,
        callers=all_callers,
        callers_identity=callers_id,
        dependencies_identity=dependencies_id,
        toolchain_files_identity=toolchain_files_id,
        toolchain_identity=runtime_toolchain,
        tcb_pin_identity=tcb_id,
        closure_identity=closure_id,
    )


@dataclass(frozen=True, slots=True)
class PatchEquivalenceSnapshot:
    """Immutable snapshot of candidate patch, artifacts, base closure, and lane."""

    schema: str
    target_branch: str
    base_revision: str
    head_revision: str
    patch_id: str
    touched_paths: tuple[str, ...]
    mode_status_digest: str
    artifact_digests: Mapping[str, str]
    base_closure: BaseClosureDigest
    lane_id: str
    platform: str
    action_name: str
    action_identity: str
    policy_identity: str
    security_gate_identity: str
    receipt_tier: str
    identity: str

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "target_branch": self.target_branch,
            "base_revision": self.base_revision,
            "head_revision": self.head_revision,
            "patch_id": self.patch_id,
            "touched_paths": list(self.touched_paths),
            "mode_status_digest": self.mode_status_digest,
            "artifact_digests": {
                key: self.artifact_digests[key] for key in sorted(self.artifact_digests)
            },
            "base_closure": self.base_closure.to_dict(),
            "lane_id": self.lane_id,
            "platform": self.platform,
            "action_name": self.action_name,
            "action_identity": self.action_identity,
            "policy_identity": self.policy_identity,
            "security_gate_identity": self.security_gate_identity,
            "receipt_tier": self.receipt_tier,
            "identity": self.identity,
        }

    @classmethod
    def from_dict(cls, value: object) -> PatchEquivalenceSnapshot:
        if not isinstance(value, Mapping):
            raise PatchReuseError(
                "release.patch_reuse_invalid_record", "snapshot must be an object"
            )
        expected = {
            "schema",
            "target_branch",
            "base_revision",
            "head_revision",
            "patch_id",
            "touched_paths",
            "mode_status_digest",
            "artifact_digests",
            "base_closure",
            "lane_id",
            "platform",
            "action_name",
            "action_identity",
            "policy_identity",
            "security_gate_identity",
            "receipt_tier",
            "identity",
        }
        if (
            set(value) != expected
            or value.get("schema") != PATCH_EQUIVALENCE_SNAPSHOT_SCHEMA
        ):
            raise PatchReuseError(
                "release.patch_reuse_invalid_record",
                "snapshot schema or fields invalid",
            )
        body = {k: v for k, v in value.items() if k != "identity"}
        if value["identity"] != canonical_identity(body).uri:
            raise PatchReuseError(
                "release.patch_reuse_identity_mismatch",
                "snapshot identity mismatch",
            )
        if _PATCH_ID.fullmatch(str(value["patch_id"])) is None:
            raise PatchReuseError(
                "release.patch_reuse_invalid_digest", "invalid patch_id"
            )
        artifacts = value["artifact_digests"]
        if (
            not isinstance(artifacts, Mapping)
            or not artifacts
            or any(
                not isinstance(k, str)
                or not k.strip()
                or not isinstance(v, str)
                or _SHA256_URI.fullmatch(v) is None
                for k, v in artifacts.items()
            )
        ):
            raise PatchReuseError(
                "release.patch_reuse_artifacts_invalid",
                "snapshot artifact_digests must be a non-empty map of sha256 digests",
            )
        if value["receipt_tier"] not in _RECEIPT_TIERS:
            raise PatchReuseError(
                "release.patch_reuse_invalid_record",
                "receipt_tier must be tier-1, tier-2, or tier-3",
            )
        base_closure = BaseClosureDigest.from_dict(value["base_closure"])
        if base_closure.base_revision != value["base_revision"]:
            raise PatchReuseError(
                "release.patch_reuse_invalid_record",
                "base_closure.base_revision does not match snapshot.base_revision",
            )
        return cls(
            schema=str(value["schema"]),
            target_branch=str(value["target_branch"]),
            base_revision=str(value["base_revision"]),
            head_revision=str(value["head_revision"]),
            patch_id=str(value["patch_id"]),
            touched_paths=tuple(str(item) for item in value["touched_paths"]),
            mode_status_digest=_require_sha256_uri(
                value["mode_status_digest"], "mode_status_digest"
            ),
            artifact_digests={str(k): str(v) for k, v in sorted(artifacts.items())},
            base_closure=base_closure,
            lane_id=str(value["lane_id"]),
            platform=str(value["platform"]),
            action_name=str(value["action_name"]),
            action_identity=_require_sha256_uri(
                value["action_identity"], "action_identity"
            ),
            policy_identity=_require_sha256_uri(
                value["policy_identity"], "policy_identity"
            ),
            security_gate_identity=_require_sha256_uri(
                value["security_gate_identity"], "security_gate_identity"
            ),
            receipt_tier=str(value["receipt_tier"]),
            identity=str(value["identity"]),
        )


def capture_patch_equivalence_snapshot(
    root: Path,
    *,
    target_branch: str,
    base_revision: str,
    head_revision: str,
    artifact_digests: Mapping[str, str],
    toolchain_identity: str,
    lane_id: str,
    platform: str,
    action_name: str,
    action_identity: str,
    policy_identity: str,
    security_gate_identity: str,
    receipt_tier: str,
    caller_paths: Sequence[str] = (),
    extra_dependency_paths: Sequence[str] = (),
    extra_toolchain_paths: Sequence[str] = (),
    tcb_pin_identity: str | None = None,
) -> PatchEquivalenceSnapshot:
    """Capture a complete cryptographic snapshot for one candidate lane."""
    if not target_branch or target_branch != target_branch.strip():
        raise PatchReuseError(
            "release.patch_reuse_invalid_record",
            "target_branch must be a non-empty trimmed branch name",
        )
    if receipt_tier not in _RECEIPT_TIERS:
        raise PatchReuseError(
            "release.patch_reuse_invalid_record",
            f"receipt_tier must be one of {sorted(_RECEIPT_TIERS)}",
        )
    if not artifact_digests:
        raise PatchReuseError(
            "release.patch_reuse_artifacts_missing",
            "artifact_digests must be non-empty",
        )
    normalized_artifacts = {
        str(k): _require_sha256_uri(v, f"artifact_digests[{k!r}]")
        for k, v in sorted(artifact_digests.items())
    }
    base_sha, head_sha, patch_id, touched_paths, mode_status_digest = (
        compute_candidate_patch_id(
            root, base_revision=base_revision, head_revision=head_revision
        )
    )
    base_closure = capture_base_dependency_closure(
        root,
        base_revision=base_sha,
        touched_paths=touched_paths,
        toolchain_identity=toolchain_identity,
        caller_paths=caller_paths,
        extra_dependency_paths=extra_dependency_paths,
        extra_toolchain_paths=extra_toolchain_paths,
        tcb_pin_identity=tcb_pin_identity,
    )
    body: dict[str, object] = {
        "schema": PATCH_EQUIVALENCE_SNAPSHOT_SCHEMA,
        "target_branch": target_branch,
        "base_revision": base_sha,
        "head_revision": head_sha,
        "patch_id": patch_id,
        "touched_paths": list(touched_paths),
        "mode_status_digest": mode_status_digest,
        "artifact_digests": normalized_artifacts,
        "base_closure": base_closure.to_dict(),
        "lane_id": lane_id,
        "platform": platform,
        "action_name": action_name,
        "action_identity": _require_sha256_uri(action_identity, "action_identity"),
        "policy_identity": _require_sha256_uri(policy_identity, "policy_identity"),
        "security_gate_identity": _require_sha256_uri(
            security_gate_identity, "security_gate_identity"
        ),
        "receipt_tier": receipt_tier,
    }
    identity = canonical_identity(body).uri
    return PatchEquivalenceSnapshot.from_dict({**body, "identity": identity})


@dataclass(frozen=True, slots=True)
class QualificationLaneVerdict:
    """Recorded, content-addressed verdict for one previously qualified lane."""

    schema: str
    lane_id: str
    platform: str
    action_name: str
    action_identity: str
    policy_identity: str
    security_gate_identity: str
    receipt_tier: str
    status: str
    recorded_at: str
    expires_at: str
    snapshot: PatchEquivalenceSnapshot
    identity: str

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "lane_id": self.lane_id,
            "platform": self.platform,
            "action_name": self.action_name,
            "action_identity": self.action_identity,
            "policy_identity": self.policy_identity,
            "security_gate_identity": self.security_gate_identity,
            "receipt_tier": self.receipt_tier,
            "status": self.status,
            "recorded_at": self.recorded_at,
            "expires_at": self.expires_at,
            "snapshot": self.snapshot.to_dict(),
            "identity": self.identity,
        }

    @classmethod
    def from_dict(cls, value: object) -> QualificationLaneVerdict:
        if not isinstance(value, Mapping):
            raise PatchReuseError(
                "release.patch_reuse_invalid_record", "verdict must be an object"
            )
        expected = {
            "schema",
            "lane_id",
            "platform",
            "action_name",
            "action_identity",
            "policy_identity",
            "security_gate_identity",
            "receipt_tier",
            "status",
            "recorded_at",
            "expires_at",
            "snapshot",
            "identity",
        }
        if (
            set(value) != expected
            or value.get("schema") != PATCH_EQUIVALENCE_VERDICT_SCHEMA
        ):
            raise PatchReuseError(
                "release.patch_reuse_invalid_record",
                "verdict schema or fields invalid",
            )
        body = {k: v for k, v in value.items() if k != "identity"}
        if value["identity"] != canonical_identity(body).uri:
            raise PatchReuseError(
                "release.patch_reuse_identity_mismatch",
                "verdict identity mismatch",
            )
        snapshot = PatchEquivalenceSnapshot.from_dict(value["snapshot"])
        _parse_utc_timestamp(value["recorded_at"], "recorded_at")
        _parse_utc_timestamp(value["expires_at"], "expires_at")
        return cls(
            schema=str(value["schema"]),
            lane_id=str(value["lane_id"]),
            platform=str(value["platform"]),
            action_name=str(value["action_name"]),
            action_identity=_require_sha256_uri(
                value["action_identity"], "action_identity"
            ),
            policy_identity=_require_sha256_uri(
                value["policy_identity"], "policy_identity"
            ),
            security_gate_identity=_require_sha256_uri(
                value["security_gate_identity"], "security_gate_identity"
            ),
            receipt_tier=str(value["receipt_tier"]),
            status=str(value["status"]),
            recorded_at=str(value["recorded_at"]),
            expires_at=str(value["expires_at"]),
            snapshot=snapshot,
            identity=str(value["identity"]),
        )


def record_qualification_lane_verdict(
    snapshot: PatchEquivalenceSnapshot,
    *,
    status: str,
    recorded_at: str,
    expires_at: str,
) -> QualificationLaneVerdict:
    """Create a content-addressed lane verdict bound to ``snapshot``."""
    if status not in {"passed", "failed", "cancelled"}:
        raise PatchReuseError(
            "release.patch_reuse_invalid_record",
            "verdict status must be passed, failed, or cancelled",
        )
    rec_dt = _parse_utc_timestamp(recorded_at, "recorded_at")
    exp_dt = _parse_utc_timestamp(expires_at, "expires_at")
    if exp_dt <= rec_dt:
        raise PatchReuseError(
            "release.patch_reuse_invalid_timestamp",
            "expires_at must be strictly after recorded_at",
        )
    body: dict[str, object] = {
        "schema": PATCH_EQUIVALENCE_VERDICT_SCHEMA,
        "lane_id": snapshot.lane_id,
        "platform": snapshot.platform,
        "action_name": snapshot.action_name,
        "action_identity": snapshot.action_identity,
        "policy_identity": snapshot.policy_identity,
        "security_gate_identity": snapshot.security_gate_identity,
        "receipt_tier": snapshot.receipt_tier,
        "status": status,
        "recorded_at": recorded_at,
        "expires_at": expires_at,
        "snapshot": snapshot.to_dict(),
    }
    identity = canonical_identity(body).uri
    return QualificationLaneVerdict.from_dict({**body, "identity": identity})


@dataclass(frozen=True, slots=True)
class QualificationReuseDecision:
    """Fail-closed reuse evaluation decision for one candidate qualification lane."""

    schema: str
    lane_id: str
    platform: str
    action_name: str
    reusable: bool
    refusal_reasons: tuple[str, ...]
    patch_id_matched: bool
    artifacts_matched: bool
    base_closure_matched: bool
    lane_policy_matched: bool
    prior_verdict_identity: str | None
    candidate_snapshot_identity: str
    identity: str

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "lane_id": self.lane_id,
            "platform": self.platform,
            "action_name": self.action_name,
            "reusable": self.reusable,
            "refusal_reasons": list(self.refusal_reasons),
            "patch_id_matched": self.patch_id_matched,
            "artifacts_matched": self.artifacts_matched,
            "base_closure_matched": self.base_closure_matched,
            "lane_policy_matched": self.lane_policy_matched,
            "prior_verdict_identity": self.prior_verdict_identity,
            "candidate_snapshot_identity": self.candidate_snapshot_identity,
            "identity": self.identity,
        }


def _verify_snapshot_integrity(snapshot: PatchEquivalenceSnapshot) -> bool:
    try:
        PatchEquivalenceSnapshot.from_dict(snapshot.to_dict())
    except PatchReuseError:
        return False
    return True


def _verify_verdict_integrity(verdict: QualificationLaneVerdict) -> bool:
    try:
        QualificationLaneVerdict.from_dict(verdict.to_dict())
    except PatchReuseError:
        return False
    return True


def evaluate_qualification_lane_reuse(
    candidate: PatchEquivalenceSnapshot,
    prior: QualificationLaneVerdict | None,
    *,
    repo_root: Path | None = None,
    now: datetime | None = None,
) -> QualificationReuseDecision:
    """Evaluate all four cryptographic patch-equivalence invariants fail-closed."""
    refusals: list[str] = []

    if not _verify_snapshot_integrity(candidate):
        refusals.append("candidate_snapshot_identity_mismatch")

    if prior is None:
        refusals.append("prior_verdict_missing")
        body: dict[str, object] = {
            "schema": PATCH_EQUIVALENCE_DECISION_SCHEMA,
            "lane_id": candidate.lane_id,
            "platform": candidate.platform,
            "action_name": candidate.action_name,
            "reusable": False,
            "refusal_reasons": refusals,
            "patch_id_matched": False,
            "artifacts_matched": False,
            "base_closure_matched": False,
            "lane_policy_matched": False,
            "prior_verdict_identity": None,
            "candidate_snapshot_identity": candidate.identity,
        }
        return QualificationReuseDecision(
            schema=PATCH_EQUIVALENCE_DECISION_SCHEMA,
            lane_id=candidate.lane_id,
            platform=candidate.platform,
            action_name=candidate.action_name,
            reusable=False,
            refusal_reasons=tuple(refusals),
            patch_id_matched=False,
            artifacts_matched=False,
            base_closure_matched=False,
            lane_policy_matched=False,
            prior_verdict_identity=None,
            candidate_snapshot_identity=candidate.identity,
            identity=canonical_identity(body).uri,
        )

    if not _verify_verdict_integrity(prior):
        refusals.append("verdict_identity_mismatch")

    prior_snap = prior.snapshot

    # Invariant 1: Normalized git patch-id --stable + touched paths + file mode/status
    patch_refusals: list[str] = []
    if candidate.patch_id != prior_snap.patch_id:
        patch_refusals.append("patch_id_mismatch")
    if candidate.touched_paths != prior_snap.touched_paths:
        patch_refusals.append("touched_paths_mismatch")
    if candidate.mode_status_digest != prior_snap.mode_status_digest:
        patch_refusals.append("patch_mode_status_mismatch")
    refusals.extend(patch_refusals)
    patch_id_matched = not patch_refusals

    # Invariant 2: Built artifact SHA-256 digests match byte-for-byte
    artifact_refusals: list[str] = []
    if not candidate.artifact_digests or not prior_snap.artifact_digests:
        artifact_refusals.append("artifact_digests_missing")
    elif dict(candidate.artifact_digests) != dict(prior_snap.artifact_digests):
        artifact_refusals.append("artifact_digest_mismatch")
    refusals.extend(artifact_refusals)
    artifacts_matched = not artifact_refusals

    # Invariant 3: Base-dependency & toolchain closure invariance
    base_refusals: list[str] = []
    if candidate.target_branch != prior_snap.target_branch:
        base_refusals.append("target_branch_mismatch")
    cand_c = candidate.base_closure
    prior_c = prior_snap.base_closure
    if cand_c.touched_inputs_identity != prior_c.touched_inputs_identity:
        base_refusals.append("base_touched_input_changed")
    if cand_c.callers_identity != prior_c.callers_identity:
        base_refusals.append("base_caller_changed")
    if cand_c.dependencies_identity != prior_c.dependencies_identity:
        base_refusals.append("dependency_closure_changed")
    if (
        cand_c.toolchain_files_identity != prior_c.toolchain_files_identity
        or cand_c.toolchain_identity != prior_c.toolchain_identity
    ):
        base_refusals.append("toolchain_closure_changed")
    if cand_c.tcb_pin_identity != prior_c.tcb_pin_identity:
        base_refusals.append("tcb_pin_changed")
    if cand_c.closure_identity != prior_c.closure_identity and not base_refusals:
        base_refusals.append("base_closure_mismatch")

    if repo_root is not None and candidate.base_revision != prior_snap.base_revision:
        try:
            if not _is_ancestor(
                repo_root, prior_snap.base_revision, candidate.base_revision
            ):
                base_refusals.append("wrong_base_lineage")
            else:
                changed_on_base_raw = _git_bytes(
                    repo_root,
                    "diff",
                    "--name-only",
                    f"{prior_snap.base_revision}..{candidate.base_revision}",
                ).stdout.decode("utf-8", errors="strict")
                changed_on_base = {
                    line.strip()
                    for line in changed_on_base_raw.splitlines()
                    if line.strip()
                }
                if changed_on_base & set(candidate.touched_paths):
                    if "base_touched_input_changed" not in base_refusals:
                        base_refusals.append("base_touched_input_changed")
                all_callers = set(prior_c.callers) | set(cand_c.callers)
                if changed_on_base & all_callers:
                    if "base_caller_changed" not in base_refusals:
                        base_refusals.append("base_caller_changed")
        except PatchReuseError:
            base_refusals.append("base_lineage_unverifiable")

    refusals.extend(base_refusals)
    base_closure_matched = not base_refusals

    # Invariant 4: Lane, platform, policy, security gate, tier, status, expiry
    lane_refusals: list[str] = []
    if (
        candidate.platform != prior.platform
        or candidate.platform != prior_snap.platform
    ):
        lane_refusals.append("target_platform_mismatch")
    if candidate.lane_id != prior.lane_id or candidate.lane_id != prior_snap.lane_id:
        lane_refusals.append("lane_id_mismatch")
    if (
        candidate.action_name != prior.action_name
        or candidate.action_identity != prior.action_identity
        or candidate.action_name != prior_snap.action_name
        or candidate.action_identity != prior_snap.action_identity
    ):
        lane_refusals.append("lane_action_mismatch")
    if (
        candidate.policy_identity != prior.policy_identity
        or candidate.policy_identity != prior_snap.policy_identity
    ):
        lane_refusals.append("policy_identity_mismatch")
    if (
        candidate.security_gate_identity != prior.security_gate_identity
        or candidate.security_gate_identity != prior_snap.security_gate_identity
    ):
        lane_refusals.append("security_gate_policy_mismatch")
    if (
        candidate.receipt_tier != prior.receipt_tier
        or candidate.receipt_tier != prior_snap.receipt_tier
    ):
        lane_refusals.append("receipt_tier_mismatch")
    if prior.status != "passed":
        lane_refusals.append("prior_verdict_not_passed")

    observed_now = (now or datetime.now(UTC)).astimezone(UTC)
    try:
        recorded_dt = _parse_utc_timestamp(prior.recorded_at, "recorded_at")
        expires_dt = _parse_utc_timestamp(prior.expires_at, "expires_at")
        if expires_dt <= recorded_dt or observed_now >= expires_dt:
            lane_refusals.append("prior_verdict_expired")
    except PatchReuseError:
        lane_refusals.append("prior_verdict_expired")

    refusals.extend(lane_refusals)
    lane_policy_matched = not lane_refusals

    # Deduplicate while preserving order
    unique_refusals = tuple(dict.fromkeys(refusals))
    reusable = len(unique_refusals) == 0

    body = {
        "schema": PATCH_EQUIVALENCE_DECISION_SCHEMA,
        "lane_id": candidate.lane_id,
        "platform": candidate.platform,
        "action_name": candidate.action_name,
        "reusable": reusable,
        "refusal_reasons": list(unique_refusals),
        "patch_id_matched": patch_id_matched,
        "artifacts_matched": artifacts_matched,
        "base_closure_matched": base_closure_matched,
        "lane_policy_matched": lane_policy_matched,
        "prior_verdict_identity": prior.identity,
        "candidate_snapshot_identity": candidate.identity,
    }
    return QualificationReuseDecision(
        schema=PATCH_EQUIVALENCE_DECISION_SCHEMA,
        lane_id=candidate.lane_id,
        platform=candidate.platform,
        action_name=candidate.action_name,
        reusable=reusable,
        refusal_reasons=unique_refusals,
        patch_id_matched=patch_id_matched,
        artifacts_matched=artifacts_matched,
        base_closure_matched=base_closure_matched,
        lane_policy_matched=lane_policy_matched,
        prior_verdict_identity=prior.identity,
        candidate_snapshot_identity=candidate.identity,
        identity=canonical_identity(body).uri,
    )


__all__ = [
    "PATCH_EQUIVALENCE_DECISION_SCHEMA",
    "PATCH_EQUIVALENCE_SNAPSHOT_SCHEMA",
    "PATCH_EQUIVALENCE_VERDICT_SCHEMA",
    "BaseClosureDigest",
    "PatchEquivalenceSnapshot",
    "PatchReuseError",
    "QualificationLaneVerdict",
    "QualificationReuseDecision",
    "capture_base_dependency_closure",
    "capture_patch_equivalence_snapshot",
    "compute_artifact_digests",
    "compute_candidate_patch_id",
    "discover_direct_callers",
    "evaluate_qualification_lane_reuse",
    "record_qualification_lane_verdict",
]
