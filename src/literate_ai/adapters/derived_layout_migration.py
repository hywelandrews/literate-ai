"""Transactional journaled full-project migration into `<project>/litai/`.

Moves all Literate AI framework-owned files of a legacy root-layout derived
project one directory down under `<project>/litai/` with no other renames,
rewrites Literate AI path references to remain valid relative to `litai/`,
preserves native application files and custom root agent instructions verbatim,
and retains a durable recovery journal whenever an interruption occurs.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from literate_ai._filesystem import (
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutPlanError,
    _fail,
)
from literate_ai.adapters.project_scaffold_placement import (
    _FRAMEWORK_IGNORE,
    _ROOT_DELEGATES,
    ScaffoldLayout,
    project_scaffold_placement,
)
from literate_ai.contracts import (
    CatalogImport,
    CatalogImportFile,
    CatalogImportsFile,
    ContentIdentity,
    HashAlgorithm,
    ProjectInitializationBaseline,
    ProjectInitializationBaselineFile,
    ProjectInitializationOrigin,
    SourceCacheRootKind,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.paths import canonical_relative_posix_path
from literate_ai.documentation import (
    _INLINE_LINK,
    _REFERENCE_DEFINITION,
    _visible_markdown_lines,
)
from literate_ai.projects import (
    PROJECT_FILENAME,
    ProjectConfigurationStore,
    ProjectError,
    serialize_project_configuration,
)

DERIVED_MIGRATION_SCHEMA = "literate-ai/derived-project-layout-migration@1"
DERIVED_JOURNAL_SCHEMA = "literate-ai/derived-layout-migration-journal@1"
DERIVED_JOURNAL_DIRNAME = ".litai-layout-migration-journal"

_ROOT_DELEGATE_SET = frozenset(_ROOT_DELEGATES)
_ROOT_APPLICATION_FILES = frozenset({"CHANGELOG.md", ".gitignore"})
_PROVENANCE_GATED_PROJECT_FILES = frozenset({*_ROOT_DELEGATES, "CHANGELOG.md"})
_CATALOG_PRESERVE_PREFIXES = frozenset(
    {
        "components",
        "samples",
        "flavors",
        "skills",
        "workflows",
        "routing",
        "mcps",
    }
)
_KNOWN_TOP_LEVEL_FRAMEWORK_FILES = frozenset(
    {
        PROJECT_FILENAME,
        "SKILL.md",
        "literate.release.json",
        "literate.test.json",
        "literate.test.example.json",
        "literate.workers.json",
        "literate.workers.example.json",
        "literate.worker-observations.json",
        "litai.harness.mk",
    }
)
_STRAY_TOP_LEVEL_FRAMEWORK_DIRS = (
    ".literate",
    ".litai-locks",
    "_build/lifecycle",
)


def _build_effective_framework_baseline(
    baseline_by_path: dict[str, ProjectInitializationBaselineFile],
    update_bases_raw: bytes | None,
) -> dict[str, str]:
    effective: dict[str, str] = {
        path: item.identity.uri for path, item in baseline_by_path.items()
    }
    if update_bases_raw is not None:
        try:
            existing_bases = json.loads(update_bases_raw.decode("utf-8"))
            if isinstance(existing_bases, dict):
                fw_map = existing_bases.get("framework")
                if not isinstance(fw_map, dict) and isinstance(
                    existing_bases.get("scopes"), dict
                ):
                    fw_map = existing_bases["scopes"].get("framework")
                if isinstance(fw_map, dict):
                    for base_path, base_uri in fw_map.items():
                        if isinstance(base_path, str) and isinstance(base_uri, str):
                            effective[base_path] = base_uri
        except (UnicodeDecodeError, ValueError):
            pass
    return effective


def _has_litai_creation_provenance(
    relative: str,
    raw: bytes,
    *,
    effective_framework_baseline: dict[str, str],
) -> bool:
    """Return True only when Literate AI has cryptographic provenance proving
    it created ``relative`` unmodified (rather than belonging to the project)."""
    expected_uri = effective_framework_baseline.get(relative)
    return expected_uri is not None and _sha256_uri(raw) == expected_uri


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sha256_uri(content: bytes) -> str:
    return f"sha256:{_sha256_bytes(content)}"


def _atomic_write_bytes(path: Path, content: bytes, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".litai-mig-", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt" and mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _journal_dir(root: Path) -> Path:
    return root / DERIVED_JOURNAL_DIRNAME


def has_derived_migration_journal(root: Path) -> bool:
    """Return True when an interrupted derived-project migration journal exists."""
    return os.path.lexists(_journal_dir(Path(root).resolve()))


def is_legacy_derived_root_project(selected: Path) -> bool:
    """Return True if ``selected`` resolves to a legacy root-layout derived project."""
    try:
        snapshot = ProjectConfigurationStore.discover(selected)
    except ProjectError:
        return False
    if snapshot is None or snapshot.definition.framework_directory is not None:
        return False
    root = snapshot.root
    if (root / "src" / "literate_ai").is_dir():
        return False
    origin = root / ".literate" / "initialization-origin.json"
    baseline = root / ".literate" / "initialization-baseline.json"
    return origin.is_file() and baseline.is_file()


def has_stray_top_level_litai_files(selected: Path) -> bool:
    """Return True if an already-contained `litai/` project still has stray
    top-level Literate AI files/directories that should consolidate into `litai/`."""
    try:
        snapshot = ProjectConfigurationStore.discover(selected)
    except ProjectError:
        return False
    if snapshot is None or snapshot.definition.framework_directory is None:
        return False
    root = snapshot.root
    if (root / "src" / "literate_ai").is_dir():
        return False
    try:
        _prepare_contained_stray_cleanup_bundle(root, snapshot)
    except ProjectLayoutPlanError:
        return False
    return True


def _check_no_links_on_path(root: Path, relative: str) -> None:
    current = root
    for part in PurePosixPath(relative).parts:
        current = current / part
        if os.path.lexists(current):
            st = os.lstat(current)
            if stat_is_link_or_reparse(st):
                _fail(
                    "path_unsafe",
                    f"symlink or reparse point is not allowed in migration scope: "
                    f"{current.relative_to(root).as_posix()}",
                )


def _walk_safe_files(
    root: Path,
    directory_rel: str,
    *,
    excluded_prefixes: tuple[str, ...] = (),
) -> tuple[list[str], list[str]]:
    """Collect regular files and dirs under ``directory_rel``, refusing symlinks."""
    _check_no_links_on_path(root, directory_rel)
    start = root.joinpath(*PurePosixPath(directory_rel).parts)
    if not os.path.lexists(start):
        return [], []
    start_st = os.lstat(start)
    if stat_is_link_or_reparse(start_st) or not stat.S_ISDIR(start_st.st_mode):
        _fail(
            "path_unsafe",
            f"framework directory is not a regular directory: {directory_rel}",
        )

    files: list[str] = []
    dirs: list[str] = [directory_rel]

    def _excluded(rel: str) -> bool:
        return any(
            rel == prefix or rel.startswith(prefix + "/")
            for prefix in excluded_prefixes
        )

    def _visit(current: Path, rel_prefix: str) -> None:
        with os.scandir(current) as entries:
            ordered = sorted(entries, key=lambda item: item.name)
        for entry in ordered:
            child_rel = f"{rel_prefix}/{entry.name}"
            if _excluded(child_rel):
                continue
            child_path = Path(entry.path)
            st = os.lstat(child_path)
            if stat_is_link_or_reparse(st):
                _fail(
                    "path_unsafe",
                    f"escaping or symbolic link refuses migration: {child_rel}",
                )
            if stat.S_ISDIR(st.st_mode):
                dirs.append(child_rel)
                _visit(child_path, child_rel)
            elif stat.S_ISREG(st.st_mode):
                files.append(child_rel)
            else:
                _fail(
                    "path_unsafe",
                    f"unsupported file type in migration scope: {child_rel}",
                )

    _visit(start, directory_rel)
    return files, dirs


def _retained_implementation_prefixes(root: Path) -> tuple[str, ...]:
    prefixes: list[str] = []
    for name in (".literate/retained-layout.json", ".literate/legacy-lift-shift.json"):
        path = root.joinpath(*PurePosixPath(name).parts)
        if not path.is_file() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        impl = data.get("implementation_directory")
        if isinstance(impl, str) and impl and impl != ".":
            prefixes.append(impl.strip("/"))
    return tuple(sorted(set(prefixes)))


def _is_catalog_preserved(relative: str) -> bool:
    for prefix in _CATALOG_PRESERVE_PREFIXES:
        if relative == prefix or relative.startswith(prefix + "/"):
            return True
    return False


def _rewrite_markdown_links(
    logical: str,
    destination: str,
    text: str,
    moved_coordinates: dict[str, str],
) -> str:
    original_lines = text.splitlines(keepends=True)
    visible = _visible_markdown_lines(text)
    for index, line in enumerate(visible):
        edits = []
        reference = _REFERENCE_DEFINITION.match(line)
        matches = (
            [(reference, 2, 3)]
            if reference is not None
            else [(m, 3, 4) for m in _INLINE_LINK.finditer(line)]
        )
        for match, first, second in matches:
            group = first if match.group(first) is not None else second
            target = match.group(group)
            parsed = urlsplit(target)
            if (
                parsed.scheme
                or parsed.netloc
                or not parsed.path
                or parsed.path.startswith("/")
            ):
                continue
            raw_path = unquote(parsed.path)
            had_trailing_slash = raw_path.endswith("/")
            old_target = posixpath.normpath(
                posixpath.join(posixpath.dirname(logical), raw_path)
            )
            if old_target.startswith(".."):
                continue
            new_target_path = moved_coordinates.get(old_target, old_target)
            relocated = posixpath.relpath(
                new_target_path, posixpath.dirname(destination) or "."
            )
            if had_trailing_slash and not relocated.endswith("/"):
                relocated += "/"
            new_target = urlunsplit(
                (
                    "",
                    "",
                    quote(relocated, safe="/@-._~"),
                    parsed.query,
                    parsed.fragment,
                )
            )
            if new_target != target:
                edits.append((*match.span(group), new_target))
        for start, stop, replacement in sorted(edits, reverse=True):
            original_lines[index] = (
                original_lines[index][:start]
                + replacement
                + original_lines[index][stop:]
            )
    return "".join(original_lines)


def _rewrite_runtime_path_tokens(
    text: str,
    token_map: dict[str, str],
) -> str:
    if not token_map:
        return text
    expanded = dict(token_map)
    for key, value in tuple(token_map.items()):
        if "/" in key:
            expanded[key.replace("/", "\\")] = value.replace("/", "\\")
    tokens = sorted(expanded, key=lambda item: (-len(item), item))
    pattern = re.compile(
        r"(?<![A-Za-z0-9_./\\-])("
        + "|".join(re.escape(item) for item in tokens)
        + r")(?![A-Za-z0-9_./\\-])"
    )
    out_lines: list[str] = []
    for line in text.splitlines(keepends=True):
        protected: list[tuple[int, int]] = []
        for match in _INLINE_LINK.finditer(line):
            protected.append(match.span(3 if match.group(3) is not None else 4))
        reference = _REFERENCE_DEFINITION.match(line)
        if reference is not None:
            protected.append(reference.span(2 if reference.group(2) is not None else 3))

        def _sub(match, spans=tuple(protected), current_line=line):
            start = match.start()
            if any(lo <= start < hi for lo, hi in spans):
                return match.group()
            prefix_start = max(0, start - 6)
            if current_line[prefix_start:start].endswith(("litai/", "litai\\")):
                return match.group()
            return expanded[match.group()]

        out_lines.append(pattern.sub(_sub, line))
    return "".join(out_lines)


def _rewrite_root_delegate(
    relative: str,
    original: bytes,
    *,
    is_baseline_unmodified: bool,
    moved_files: set[str],
    placement: Any,
) -> bytes:
    """Update root agent entrypoint to point to litai/SKILL.md, keeping custom text."""
    if is_baseline_unmodified:
        return placement.plan_delegate(relative, None).content

    text = original.decode("utf-8")
    if relative == ".cursor/rules/literate-ai.mdc":
        updated = text.replace("../../SKILL.md", "../../litai/SKILL.md")
        updated = re.sub(
            r"(?<!litai/)(?<!\.\./\.\./)\bSKILL\.md\b",
            "litai/SKILL.md",
            updated,
        )
        if "litai/SKILL.md" not in updated:
            updated = "Read and follow `../../litai/SKILL.md`.\n\n" + updated
        return updated.encode("utf-8")

    if relative == "agents/openai.yaml":
        updated = re.sub(r"(?<!litai/)\bSKILL\.md\b", "litai/SKILL.md", text)
        if "litai/SKILL.md" not in updated:
            updated = "# Project authority: litai/SKILL.md\n" + updated
        return updated.encode("utf-8")

    # AGENTS.md / CLAUDE.md: rewrite legacy paths in place and keep all custom lines.
    token_map: dict[str, str] = {"SKILL.md": "litai/SKILL.md"}
    for candidate in (
        "skills/agent/align-workers/SKILL.md",
        "docs/user/bootstrap.md",
        "literate.project.json",
    ):
        if candidate in moved_files:
            token_map[candidate] = f"litai/{candidate}"
    moved_coordinates = {item: f"litai/{item}" for item in moved_files}
    updated = _rewrite_markdown_links(relative, relative, text, moved_coordinates)
    updated = _rewrite_runtime_path_tokens(updated, token_map)
    if "litai/SKILL.md" not in updated:
        updated = "Read and follow [project authority](litai/SKILL.md).\n\n" + updated
    return updated.encode("utf-8")


def _rewrite_project_definition(
    definition: Any,
    moved_dirs: set[str],
    moved_files: set[str],
) -> Any:
    def _prefix_root(value: str) -> str:
        if value.startswith("litai/"):
            return value
        if value in moved_dirs or any(
            item.startswith(value + "/") for item in moved_files
        ):
            return f"litai/{value}"
        return value

    def _prefix_file(value: str) -> str:
        if value.startswith("litai/"):
            return value
        return f"litai/{value}" if value in moved_files else value

    policy = definition.repository_policy
    work_queue = _prefix_file(policy.work_queue)
    sample_roots = tuple(_prefix_root(item) for item in policy.sample_component_roots)
    default_component = (
        _prefix_root(policy.default_component)
        if policy.default_component is not None
        and not policy.default_component.startswith("component://")
        else policy.default_component
    )
    new_policy = replace(
        policy,
        work_queue=work_queue,
        sample_component_roots=sample_roots,
        default_component=default_component,
    )

    source_cache = definition.source_cache
    if source_cache is not None:
        new_targets = []
        for target in source_cache.targets:
            if (
                target.root_kind is SourceCacheRootKind.PROJECT_RELATIVE
                and not target.root_reference.startswith("litai/")
            ):
                target = replace(
                    target, root_reference=f"litai/{target.root_reference}"
                )
            new_targets.append(target)
        source_cache = replace(source_cache, targets=tuple(new_targets))

    intelligence = definition.source_intelligence
    if (
        intelligence.artifact_path is not None
        and not intelligence.artifact_path.startswith("litai/")
    ):
        intelligence = replace(
            intelligence, artifact_path=f"litai/{intelligence.artifact_path}"
        )

    test_receipt = (
        None
        if definition.test_receipt is None
        else definition.test_receipt
        if definition.test_receipt.startswith("litai/")
        else f"litai/{definition.test_receipt}"
    )
    log_dir = (
        definition.log_dir
        if definition.log_dir.startswith("litai/")
        else f"litai/{definition.log_dir}"
    )
    agent_skill = _prefix_file(definition.agent_skill)
    component_flavor_selectors = {
        _prefix_root(component_path): selectors
        for component_path, selectors in definition.component_flavor_selectors.items()
    }

    configured_entrypoints = (
        _ROOT_DELEGATES
        if definition.agent_entrypoints is None
        else definition.agent_entrypoints
    )
    return replace(
        definition,
        framework_directory="litai",
        agent_skill=agent_skill,
        agent_entrypoints=tuple(
            entry for entry in configured_entrypoints if entry not in moved_files
        ),
        component_roots=tuple(_prefix_root(r) for r in definition.component_roots),
        flavor_roots=tuple(_prefix_root(r) for r in definition.flavor_roots),
        skill_roots=tuple(_prefix_root(r) for r in definition.skill_roots),
        workflow_roots=tuple(_prefix_root(r) for r in definition.workflow_roots),
        routing_roots=tuple(_prefix_root(r) for r in definition.routing_roots),
        mcp_roots=tuple(_prefix_root(r) for r in definition.mcp_roots),
        documentation_roots=tuple(
            _prefix_root(r) for r in definition.documentation_roots
        ),
        component_flavor_selectors=component_flavor_selectors,
        test_receipt=test_receipt,
        log_dir=log_dir,
        repository_policy=new_policy,
        source_cache=source_cache,
        source_intelligence=intelligence,
    )


def _rewrite_release_policy(
    raw: bytes, moved_files: set[str], moved_dirs: set[str]
) -> bytes:
    value = json.loads(raw.decode("utf-8"))
    binding = value.get("version_authority")
    if isinstance(binding, dict):
        path = binding.get("path")
        if (
            isinstance(path, str)
            and not path.startswith("litai/")
            and path in moved_files
        ):
            binding["path"] = f"litai/{path}"
    gate = value.get("gate")
    if isinstance(gate, dict):
        argv = gate.get("argv")
        if isinstance(argv, list) and argv[:2] == ["litai", "test"] and len(argv) > 2:
            target = str(argv[2]).rstrip("/")
            if not target.startswith("litai/") and (
                target in moved_files
                or target in moved_dirs
                or f"{target}/component.md" in moved_files
            ):
                argv[2] = f"litai/{argv[2]}"
    contributions = value.get("contributions")
    if isinstance(contributions, dict):
        ledger = contributions.get("roadmap_goal_manifest")
        if (
            isinstance(ledger, str)
            and not ledger.startswith("litai/")
            and ledger in moved_files
        ):
            contributions["roadmap_goal_manifest"] = f"litai/{ledger}"
    changelog = value.get("changelog")
    if isinstance(changelog, dict):
        changelog_path = changelog.get("path")
        if (
            isinstance(changelog_path, str)
            and not changelog_path.startswith("litai/")
            and changelog_path in moved_files
        ):
            changelog["path"] = f"litai/{changelog_path}"
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _rewrite_release_goals(raw: bytes, moved_files: set[str]) -> bytes:
    value = json.loads(raw.decode("utf-8"))
    roadmap = value.get("roadmap")
    if (
        isinstance(roadmap, str)
        and not roadmap.startswith("litai/")
        and roadmap in moved_files
    ):
        value["roadmap"] = f"litai/{roadmap}"
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _rewrite_imports_file(raw: bytes, moved_files: set[str]) -> bytes:
    parsed = CatalogImportsFile.from_dict(json.loads(raw.decode("utf-8")))
    new_imports: list[CatalogImport] = []
    for item in parsed.imports:
        new_files = tuple(
            CatalogImportFile(
                path=(
                    f"litai/{f.path}"
                    if not f.path.startswith("litai/") and f.path in moved_files
                    else f.path
                ),
                identity=f.identity,
            )
            for f in item.files
        )
        new_imports.append(replace(item, files=new_files))
    updated = CatalogImportsFile(imports=tuple(new_imports), decisions=parsed.decisions)
    return (json.dumps(updated.to_dict(), indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def _rewrite_update_bases(
    raw: bytes,
    moved_files: set[str],
    migrated_unmodified_content: dict[str, bytes],
) -> bytes:
    import base64

    data = json.loads(raw.decode("utf-8"))

    def _remap_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
        remapped: dict[str, Any] = {}
        for path, value in mapping.items():
            new_path = (
                f"litai/{path}"
                if not path.startswith("litai/") and path in moved_files
                else path
            )
            remapped[new_path] = value
        return remapped

    # Canonical `literate-ai/update-bases@1` stores `framework`, `catalog`,
    # `sources`, and `blobs` as top-level mappings. Remap all three path maps
    # so post-migration `litai update` retains exact three-way merge baselines
    # for both framework templates and inherited catalogs.
    for mapping_name in ("framework", "catalog", "sources"):
        mapping = data.get(mapping_name)
        if isinstance(mapping, dict):
            data[mapping_name] = _remap_mapping(mapping)

    # Also support any legacy nested `scopes` structure defensively.
    scopes = data.get("scopes")
    if isinstance(scopes, dict):
        for scope_name in ("framework", "catalog"):
            mapping = scopes.get(scope_name)
            if isinstance(mapping, dict):
                scopes[scope_name] = _remap_mapping(mapping)

    blobs = data.get("blobs")
    framework_scope = data.get("framework")
    if not isinstance(framework_scope, dict) and isinstance(scopes, dict):
        framework_scope = scopes.get("framework")
    if isinstance(framework_scope, dict) and isinstance(blobs, dict):
        for dest_path, content in migrated_unmodified_content.items():
            if dest_path.startswith((".literate/", "litai/.literate/")):
                continue
            uri = _sha256_uri(content)
            framework_scope[dest_path] = uri
            blobs[uri] = base64.b64encode(content).decode("ascii")
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _find_migration_journal_root(selected: Path) -> Path | None:
    current = Path(selected).resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if has_derived_migration_journal(candidate):
            return candidate
    return None


def _prepare_contained_stray_cleanup_bundle(
    root: Path, snapshot: Any
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    """Inspect an already-contained `litai/` project for stray top-level
    Literate AI files/directories and stage safe consolidation into `litai/`."""
    if (root / "src" / "literate_ai").is_dir():
        _fail(
            "framework_repository",
            "framework authoring repository does not migrate into litai/",
        )
    definition = snapshot.definition
    if definition.framework_directory != "litai":
        _fail(
            "already_contained",
            "project already uses a contained framework directory",
        )
    litai_root = root / "litai"
    require_safe_directory(litai_root)

    # Load provenance from litai/.literate/ when available so shared project
    # files (CLAUDE.md, AGENT.md, AGENTS.md, CHANGELOG.md, .cursor/rules/...)
    # are ONLY claimed if Literate AI has cryptographic provenance proving it
    # created them unmodified.
    baseline: ProjectInitializationBaseline | None = None
    baseline_by_path: dict[str, ProjectInitializationBaselineFile] = {}
    effective_framework_baseline: dict[str, str] = {}
    baseline_path = litai_root / ".literate" / "initialization-baseline.json"
    update_bases_path = litai_root / ".literate" / "update-bases.json"
    update_bases_raw: bytes | None = None
    if baseline_path.is_file() and not baseline_path.is_symlink():
        try:
            baseline = ProjectInitializationBaseline.from_dict(
                json.loads(baseline_path.read_text(encoding="utf-8"))
            )
            baseline_by_path = {item.path: item for item in baseline.files}
        except (OSError, ValueError, TypeError):
            baseline = None
    if update_bases_path.is_file() and not update_bases_path.is_symlink():
        try:
            update_bases_raw = update_bases_path.read_bytes()
        except OSError:
            update_bases_raw = None
    effective_framework_baseline = _build_effective_framework_baseline(
        baseline_by_path, update_bases_raw
    )

    excluded_prefixes = _retained_implementation_prefixes(root)
    moved_files_set: set[str] = set()
    moved_dirs_set: set[str] = set()

    # 1. Unambiguously Literate AI-owned stray top-level directories.
    # Minimal native projects (baseline.profile == "native") are born inside
    # `litai/` and explicitly treat application-root `.literate/` as
    # application content (see project_updates.py).
    is_native_profile = baseline is not None and baseline.profile == "native"
    stray_dirs: list[str] = [
        d
        for d in _STRAY_TOP_LEVEL_FRAMEWORK_DIRS
        if not (is_native_profile and d == ".literate")
    ]
    codegraph_dir = root / ".codegraph"
    if (
        codegraph_dir.is_dir()
        and not codegraph_dir.is_symlink()
        and any(
            (codegraph_dir / marker).exists()
            for marker in ("codegraph.db", "codegraph.lock")
        )
    ):
        stray_dirs.append(".codegraph")
    for rel_dir in stray_dirs:
        if any(
            rel_dir == prefix or rel_dir.startswith(prefix + "/")
            for prefix in excluded_prefixes
        ):
            continue
        candidate = root.joinpath(*PurePosixPath(rel_dir).parts)
        if not os.path.lexists(candidate):
            continue
        files, dirs = _walk_safe_files(
            root, rel_dir, excluded_prefixes=excluded_prefixes
        )
        moved_files_set.update(files)
        moved_dirs_set.update(dirs)
        parent = PurePosixPath(rel_dir).parent.as_posix()
        if parent not in {"", "."}:
            moved_dirs_set.add(parent)

    # 2. Unambiguously Literate AI-owned stray top-level files.
    for rel_file in sorted(_KNOWN_TOP_LEVEL_FRAMEWORK_FILES):
        if any(
            rel_file == prefix or rel_file.startswith(prefix + "/")
            for prefix in excluded_prefixes
        ):
            continue
        _check_no_links_on_path(root, rel_file)
        candidate = root.joinpath(*PurePosixPath(rel_file).parts)
        if not os.path.lexists(candidate):
            continue
        st = os.lstat(candidate)
        if stat_is_link_or_reparse(st):
            _fail(
                "path_unsafe", f"symbolic link refuses containment cleanup: {rel_file}"
            )
        if stat.S_ISREG(st.st_mode):
            moved_files_set.add(rel_file)

    # 3. Provenance-gated shared files (CLAUDE.md, AGENT.md, AGENTS.md,
    #    CHANGELOG.md, .cursor/rules/literate-ai.mdc, agents/openai.yaml):
    #    ONLY move if cryptographic provenance proves Literate AI added them
    #    unmodified. Otherwise they belong to the project and stay untouched.
    for rel_file in sorted(_PROVENANCE_GATED_PROJECT_FILES):
        if any(
            rel_file == prefix or rel_file.startswith(prefix + "/")
            for prefix in excluded_prefixes
        ):
            continue
        _check_no_links_on_path(root, rel_file)
        candidate = root.joinpath(*PurePosixPath(rel_file).parts)
        if not os.path.lexists(candidate):
            continue
        st = os.lstat(candidate)
        if stat_is_link_or_reparse(st) or not stat.S_ISREG(st.st_mode):
            continue
        raw = candidate.read_bytes()
        if _has_litai_creation_provenance(
            rel_file,
            raw,
            effective_framework_baseline=effective_framework_baseline,
        ):
            moved_files_set.add(rel_file)
            parent = PurePosixPath(rel_file).parent
            while parent.as_posix() not in {"", "."}:
                moved_dirs_set.add(parent.as_posix())
                parent = parent.parent

    if not moved_files_set and not moved_dirs_set:
        _fail(
            "already_contained",
            "project already uses the contained litai/ framework directory",
        )

    for rel in sorted(moved_files_set):
        canonical_relative_posix_path(rel, label="stray containment member")

    original_bytes: dict[str, bytes] = {}
    original_modes: dict[str, int] = {}
    staged_bytes: dict[str, bytes] = {}
    deduplicated: set[str] = set()
    preexisting_litai_updates: dict[str, tuple[bytes, bytes, int]] = {}
    migrated_unmodified_content: dict[str, bytes] = {}

    for rel in sorted(moved_files_set):
        src = root.joinpath(*PurePosixPath(rel).parts)
        raw = src.read_bytes()
        original_bytes[rel] = raw
        original_modes[rel] = stat.S_IMODE(os.lstat(src).st_mode)
        dest_rel = f"litai/{rel}"
        dest_path = root.joinpath(*PurePosixPath(dest_rel).parts)
        if os.path.lexists(dest_path):
            dest_st = os.lstat(dest_path)
            if stat_is_link_or_reparse(dest_st) or not stat.S_ISREG(dest_st.st_mode):
                _fail("path_unsafe", f"destination is not a regular file: {dest_rel}")
            if dest_path.read_bytes() == raw:
                deduplicated.add(rel)
                continue
            _fail(
                "target_occupied",
                f"stray top-level file {rel} conflicts with existing {dest_rel}",
            )
        staged_bytes[dest_rel] = raw

    # Update litai/literate.project.json if a moved file was in agent_entrypoints.
    existing_entrypoints = definition.agent_entrypoints
    configured_entrypoints = (
        _ROOT_DELEGATES if existing_entrypoints is None else existing_entrypoints
    )
    if any(entry in moved_files_set for entry in configured_entrypoints):
        remaining_entrypoints = tuple(
            entry for entry in configured_entrypoints if entry not in moved_files_set
        )
        manifest_path = litai_root / PROJECT_FILENAME
        old_manifest = manifest_path.read_bytes()
        new_manifest = serialize_project_configuration(
            replace(definition, agent_entrypoints=remaining_entrypoints)
        )
        if new_manifest != old_manifest:
            preexisting_litai_updates[f"litai/{PROJECT_FILENAME}"] = (
                old_manifest,
                new_manifest,
                stat.S_IMODE(os.lstat(manifest_path).st_mode),
            )

    # Update litai/literate.release.json if provenance-verified CHANGELOG.md moved.
    release_policy_path = litai_root / "literate.release.json"
    if (
        "CHANGELOG.md" in moved_files_set
        and release_policy_path.is_file()
        and not os.path.islink(release_policy_path)
    ):
        old_release_policy = release_policy_path.read_bytes()
        try:
            new_release_policy = _rewrite_release_policy(
                old_release_policy, moved_files_set, moved_dirs_set
            )
        except Exception:
            new_release_policy = old_release_policy
        if new_release_policy != old_release_policy:
            preexisting_litai_updates["litai/literate.release.json"] = (
                old_release_policy,
                new_release_policy,
                stat.S_IMODE(os.lstat(release_policy_path).st_mode),
            )

    # Update litai/.literate/initialization-baseline.json for any moved root paths.
    if baseline is not None and any(
        item.path in moved_files_set for item in baseline.files
    ):
        old_baseline = baseline_path.read_bytes()
        new_files: list[ProjectInitializationBaselineFile] = []
        seen_paths: set[str] = set()
        for item in baseline.files:
            mapped = f"litai/{item.path}" if item.path in moved_files_set else item.path
            if mapped in seen_paths:
                continue
            seen_paths.add(mapped)
            new_files.append(
                ProjectInitializationBaselineFile(mapped, item.size, item.identity)
            )
        updated_baseline = ProjectInitializationBaseline(
            origin_identity=baseline.origin_identity,
            template_protocol=baseline.template_protocol,
            files=tuple(sorted(new_files, key=lambda row: row.path)),
            profile=baseline.profile,
        )
        new_baseline_bytes = canonical_json_bytes(updated_baseline.to_dict()) + b"\n"
        if new_baseline_bytes != old_baseline:
            preexisting_litai_updates[
                "litai/.literate/initialization-baseline.json"
            ] = (
                old_baseline,
                new_baseline_bytes,
                stat.S_IMODE(os.lstat(baseline_path).st_mode),
            )

    # Update litai/.literate/update-bases.json if any moved path was tracked at root.
    if update_bases_raw is not None:
        rewritten_bases = _rewrite_update_bases(
            update_bases_raw, moved_files_set, migrated_unmodified_content
        )
        if rewritten_bases != update_bases_raw:
            preexisting_litai_updates["litai/.literate/update-bases.json"] = (
                update_bases_raw,
                rewritten_bases,
                stat.S_IMODE(os.lstat(update_bases_path).st_mode),
            )

    moves_report = [
        {
            "source": rel,
            "destination": f"litai/{rel}",
            "original_sha256": _sha256_uri(original_bytes[rel]),
            "migrated_sha256": _sha256_uri(
                original_bytes[rel]
                if rel in deduplicated
                else staged_bytes[f"litai/{rel}"]
            ),
            "rewritten": False,
            **({"deduplicated": True} if rel in deduplicated else {}),
        }
        for rel in sorted(moved_files_set)
    ]

    plan_body: dict[str, Any] = {
        "schema": DERIVED_MIGRATION_SCHEMA,
        "mode": "containment-cleanup",
        "project": str(root),
        "project_id": definition.project_id,
        "framework_directory": "litai",
        "moves": moves_report,
        "directories": [f"litai/{d}" for d in sorted(moved_dirs_set)],
        "root_edits": [],
        "created": [],
        "applicable": True,
        "writes": False,
    }
    plan_body["plan_identity"] = canonical_identity(plan_body).uri

    bundle = {
        "mode": "containment-cleanup",
        "moved_files": sorted(moved_files_set),
        "moved_dirs": sorted(moved_dirs_set),
        "original_bytes": original_bytes,
        "original_modes": original_modes,
        "staged_bytes": staged_bytes,
        "root_edit_bytes": {},
        "preexisting_litai_updates": preexisting_litai_updates,
        "created_files": {},
        "had_authority_review": False,
    }
    return root, plan_body, bundle


def _prepare_migration_bundle(
    selected: Path,
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    """Inspect a derived project and stage full-containment migration or cleanup."""
    if _find_migration_journal_root(selected) is not None:
        _fail(
            "dirty_state",
            "interrupted layout migration journal is present; run "
            "`litai project layout recover` before migrating or updating",
        )
    try:
        snapshot = ProjectConfigurationStore.discover(selected)
    except ProjectError as exc:
        raise ProjectLayoutPlanError(
            exc.code.removeprefix("project."), exc.message
        ) from exc
    if snapshot is None:
        _fail("migration_profile", "no canonical legacy project is discoverable")
    root = snapshot.root
    require_safe_directory(root)
    if has_derived_migration_journal(root):
        _fail(
            "dirty_state",
            "interrupted layout migration journal is present; run "
            "`litai project layout recover` before migrating or updating",
        )
    if snapshot.definition.framework_directory is not None:
        return _prepare_contained_stray_cleanup_bundle(root, snapshot)
    if (root / "src" / "literate_ai").is_dir():
        _fail(
            "framework_repository",
            "framework authoring repository does not migrate into litai/",
        )

    # Check destination collision BEFORE touching anything.
    litai_path = root / "litai"
    if os.path.lexists(litai_path):
        st = os.lstat(litai_path)
        if stat_is_link_or_reparse(st):
            _fail(
                "path_unsafe",
                "destination litai is a symbolic link or reparse point",
            )
        _fail(
            "target_occupied",
            "destination litai/ already exists and cannot be overwritten",
        )

    # Validate origin & baseline provenance.
    origin_rel = ".literate/initialization-origin.json"
    baseline_rel = ".literate/initialization-baseline.json"
    _check_no_links_on_path(root, origin_rel)
    _check_no_links_on_path(root, baseline_rel)
    origin_path = root.joinpath(*PurePosixPath(origin_rel).parts)
    baseline_path = root.joinpath(*PurePosixPath(baseline_rel).parts)
    if not origin_path.is_file() or not baseline_path.is_file():
        _fail(
            "provenance_missing",
            "legacy derived project requires .literate initialization origin "
            "and baseline",
        )
    try:
        origin = ProjectInitializationOrigin.from_dict(
            json.loads(origin_path.read_text(encoding="utf-8"))
        )
        baseline = ProjectInitializationBaseline.from_dict(
            json.loads(baseline_path.read_text(encoding="utf-8"))
        )
    except (OSError, ValueError, TypeError) as exc:
        _fail("provenance_invalid", f"initialization provenance is invalid: {exc}")
    if baseline.origin_identity != origin.identity:
        _fail("provenance_invalid", "initialization origin and baseline disagree")

    baseline_by_path = {item.path: item for item in baseline.files}
    excluded_prefixes = _retained_implementation_prefixes(root)
    definition = snapshot.definition

    # Collect all framework-owned directories to move 1-to-1 into litai/<dir>.
    candidate_dirs: set[str] = {".literate"}
    for field in (
        "component_roots",
        "flavor_roots",
        "skill_roots",
        "workflow_roots",
        "routing_roots",
        "mcp_roots",
        "documentation_roots",
    ):
        for entry in getattr(definition, field):
            if not entry.startswith("litai/"):
                candidate_dirs.add(entry)
    if definition.test_receipt is not None:
        receipt_parent = PurePosixPath(definition.test_receipt).parent.as_posix()
        if receipt_parent not in {"", "."} and not receipt_parent.startswith("litai/"):
            candidate_dirs.add(receipt_parent)
    if (
        definition.log_dir
        and not definition.log_dir.startswith("litai/")
        and os.path.lexists(root / definition.log_dir)
    ):
        candidate_dirs.add(definition.log_dir)
    if definition.source_cache is not None:
        for target in definition.source_cache.targets:
            if (
                target.root_kind is SourceCacheRootKind.PROJECT_RELATIVE
                and not target.root_reference.startswith("litai/")
                and os.path.lexists(root / target.root_reference)
            ):
                candidate_dirs.add(target.root_reference)
    if (
        definition.source_intelligence.artifact_path is not None
        and not definition.source_intelligence.artifact_path.startswith("litai/")
    ):
        art_parent = PurePosixPath(
            definition.source_intelligence.artifact_path
        ).parent.as_posix()
        if art_parent not in {"", "."} and os.path.lexists(root / art_parent):
            candidate_dirs.add(art_parent)

    # Also inspect any top-level directories containing baseline-recorded files
    # (such as scripts/bootstrap_litai.py), excluding root-delegate parents.
    for item_path in baseline_by_path:
        if item_path in _ROOT_DELEGATE_SET or item_path in _ROOT_APPLICATION_FILES:
            continue
        if any(
            item_path == prefix or item_path.startswith(prefix + "/")
            for prefix in excluded_prefixes
        ):
            continue
        parts = PurePosixPath(item_path).parts
        if len(parts) > 1 and parts[0] not in {".cursor", "agents", "litai"}:
            # Only move specific baseline files from shared dirs like scripts/,
            # unless the directory itself is a declared framework root.
            pass

    moved_files_set: set[str] = set()
    moved_dirs_set: set[str] = set()
    for rel_dir in sorted(candidate_dirs):
        if any(
            rel_dir == prefix or rel_dir.startswith(prefix + "/")
            for prefix in excluded_prefixes
        ):
            continue
        if not os.path.lexists(root.joinpath(*PurePosixPath(rel_dir).parts)):
            continue
        files, dirs = _walk_safe_files(
            root, rel_dir, excluded_prefixes=excluded_prefixes
        )
        moved_files_set.update(files)
        moved_dirs_set.update(dirs)

    # Collect individual framework-owned files (manifest, agent_skill, release/test/
    # worker configs, baseline-owned files outside root delegates/CHANGELOG/.gitignore).
    individual_candidates: set[str] = set(_KNOWN_TOP_LEVEL_FRAMEWORK_FILES)
    if not definition.agent_skill.startswith("litai/"):
        individual_candidates.add(definition.agent_skill)
    for item_path in baseline_by_path:
        if item_path in _ROOT_DELEGATE_SET or item_path in _ROOT_APPLICATION_FILES:
            continue
        if item_path.startswith("litai/"):
            continue
        if any(
            item_path == prefix or item_path.startswith(prefix + "/")
            for prefix in excluded_prefixes
        ):
            continue
        individual_candidates.add(item_path)

    for rel_file in sorted(individual_candidates):
        _check_no_links_on_path(root, rel_file)
        candidate = root.joinpath(*PurePosixPath(rel_file).parts)
        if not os.path.lexists(candidate):
            continue
        st = os.lstat(candidate)
        if stat_is_link_or_reparse(st):
            _fail("path_unsafe", f"symbolic link refuses migration: {rel_file}")
        if stat.S_ISREG(st.st_mode):
            moved_files_set.add(rel_file)
            parent = PurePosixPath(rel_file).parent.as_posix()
            if parent not in {"", "."}:
                moved_dirs_set.add(parent)

    # Build the effective pre-migration framework baseline by overlaying
    # `.literate/update-bases.json["framework"]` onto initialization-baseline.json,
    # matching `FilesystemProjectUpdateAdapter.plan()`. Otherwise a file updated
    # by an earlier `litai update` (e.g. 1.0 -> 1.2) whose bytes match its latest
    # framework base would not be recognized as unmodified during relocation and
    # would falsely turn into a conflict after path-token rewriting.
    update_bases_file = root / ".literate" / "update-bases.json"
    update_bases_raw = (
        update_bases_file.read_bytes()
        if update_bases_file.is_file() and not update_bases_file.is_symlink()
        else None
    )
    effective_framework_baseline = _build_effective_framework_baseline(
        baseline_by_path, update_bases_raw
    )

    # Check provenance-gated shared files (CLAUDE.md, AGENT.md, AGENTS.md,
    # CHANGELOG.md, .cursor/rules/literate-ai.mdc, agents/openai.yaml):
    # - If clear provenance proves Literate AI added the file unmodified, it IS
    #   owned by Literate AI and moves into litai/<path>.
    # - Otherwise it belongs to the project and stays untouched at root (if it
    #   was an existing customized root delegate, preserve custom instructions
    #   while updating only its Literate AI entrypoint link to litai/SKILL.md).
    present_delegates: list[str] = []
    declared_entrypoints = (
        set(_ROOT_DELEGATES)
        if definition.agent_entrypoints is None
        else set(definition.agent_entrypoints)
    )
    for rel in sorted(_PROVENANCE_GATED_PROJECT_FILES):
        _check_no_links_on_path(root, rel)
        candidate = root.joinpath(*PurePosixPath(rel).parts)
        if not os.path.lexists(candidate):
            continue
        st = os.lstat(candidate)
        if stat_is_link_or_reparse(st) or not stat.S_ISREG(st.st_mode):
            if rel in _ROOT_DELEGATE_SET:
                _fail("path_unsafe", f"root delegate is not a regular file: {rel}")
            continue
        raw = candidate.read_bytes()
        if _has_litai_creation_provenance(
            rel,
            raw,
            effective_framework_baseline=effective_framework_baseline,
        ):
            moved_files_set.add(rel)
            parent = PurePosixPath(rel).parent
            while parent.as_posix() not in {"", "."}:
                moved_dirs_set.add(parent.as_posix())
                parent = parent.parent
        elif rel in _ROOT_DELEGATE_SET and rel in declared_entrypoints:
            present_delegates.append(rel)

    # Validate canonical relative paths for all moved files.
    for rel in sorted(moved_files_set):
        canonical_relative_posix_path(rel, label="legacy migration member")

    # Build placement helper (only for rendering customized root delegates cleanly).
    placement = project_scaffold_placement(
        root,
        (*_ROOT_DELEGATES, PROJECT_FILENAME, definition.agent_skill),
        layout=ScaffoldLayout.DERIVED_CONTAINED,
        agent_entrypoints=tuple(present_delegates),
    )

    # Build coordinate maps for rewriting references.
    moved_coordinates: dict[str, str] = {
        item: f"litai/{item}" for item in sorted(moved_files_set)
    }
    for d in sorted(moved_dirs_set):
        moved_coordinates[d] = f"litai/{d}"

    token_map: dict[str, str] = {}
    for item in sorted(moved_files_set):
        if (
            item.startswith(".literate/")
            or item
            in {
                PROJECT_FILENAME,
                definition.agent_skill,
                "literate.release.json",
                "literate.test.example.json",
                "literate.workers.example.json",
                "scripts/bootstrap_litai.py",
            }
            or item.startswith(
                ("docs/", "skills/agent/", "verification/", "samples/", "components/")
            )
        ):
            token_map[item] = f"litai/{item}"
    for d in (
        "skills/agent/",
        "docs/",
        "flavors/build-bazel/",
        "skills/specification-to-source/bazel-build-system/",
        "skills/specification-to-source/",
        "samples/hello-component",
    ):
        stripped = d.rstrip("/")
        if stripped in moved_dirs_set or any(
            item.startswith(stripped + "/") for item in moved_files_set
        ):
            token_map[d] = f"litai/{d}"
    if "components" in moved_dirs_set:
        token_map["components/NAME/component.md"] = "litai/components/NAME/component.md"

    # Compute rewritten content for every moved file.
    original_bytes: dict[str, bytes] = {}
    original_modes: dict[str, int] = {}
    staged_bytes: dict[str, bytes] = {}
    migrated_unmodified_content: dict[str, bytes] = {}

    for rel in sorted(moved_files_set):
        src = root.joinpath(*PurePosixPath(rel).parts)
        raw = src.read_bytes()
        original_bytes[rel] = raw
        original_modes[rel] = stat.S_IMODE(os.lstat(src).st_mode)

    # 1. Rewrite regular moved files (except baseline & update-bases, handled below).
    new_definition = _rewrite_project_definition(
        definition, moved_dirs_set, moved_files_set
    )
    for rel in sorted(moved_files_set):
        if rel in {baseline_rel, ".literate/update-bases.json"}:
            continue
        raw = original_bytes[rel]
        dest = f"litai/{rel}"
        rewritten = raw
        if rel == PROJECT_FILENAME:
            rewritten = serialize_project_configuration(new_definition)
        elif rel == "literate.release.json":
            rewritten = _rewrite_release_policy(raw, moved_files_set, moved_dirs_set)
        elif rel == "docs/roadmap/release-goals.json":
            rewritten = _rewrite_release_goals(raw, moved_files_set)
        elif rel == CatalogImportsFile.PATH:
            rewritten = _rewrite_imports_file(raw, moved_files_set)
        elif rel.endswith((".md", ".mdc")) and not _is_catalog_preserved(rel):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                rewritten = raw
            else:
                updated_text = _rewrite_markdown_links(
                    rel, dest, text, moved_coordinates
                )
                updated_text = _rewrite_runtime_path_tokens(updated_text, token_map)
                rewritten = updated_text.encode("utf-8")
        staged_bytes[dest] = rewritten
        expected_uri = effective_framework_baseline.get(rel)
        if (
            expected_uri is not None
            and _sha256_uri(raw) == expected_uri
            and rewritten != raw
        ):
            migrated_unmodified_content[dest] = rewritten

    # 2. Rewrite root delegates (preserving custom instructions!).
    root_edits: dict[str, dict[str, Any]] = {}
    root_edit_bytes: dict[str, tuple[bytes, bytes, int]] = {}
    for delegate in present_delegates:
        path = root.joinpath(*PurePosixPath(delegate).parts)
        raw = path.read_bytes()
        mode = stat.S_IMODE(os.lstat(path).st_mode)
        expected_uri = effective_framework_baseline.get(delegate)
        is_unmodified = expected_uri is not None and _sha256_uri(raw) == expected_uri
        rewritten = _rewrite_root_delegate(
            delegate,
            raw,
            is_baseline_unmodified=is_unmodified,
            moved_files=moved_files_set,
            placement=placement,
        )
        if rewritten != raw:
            root_edits[delegate] = {
                "path": delegate,
                "original_sha256": _sha256_uri(raw),
                "edited_sha256": _sha256_uri(rewritten),
                "customized": not is_unmodified,
            }
            root_edit_bytes[delegate] = (raw, rewritten, mode)
            if is_unmodified:
                migrated_unmodified_content[delegate] = rewritten

    # 3. Create litai/.gitignore (leaving root .gitignore completely untouched!).
    created_files: dict[str, bytes] = {}
    if "litai/.gitignore" not in staged_bytes:
        created_files["litai/.gitignore"] = _FRAMEWORK_IGNORE
        staged_bytes["litai/.gitignore"] = _FRAMEWORK_IGNORE

    # 4. Rewrite .literate/update-bases.json (if present).
    if ".literate/update-bases.json" in moved_files_set:
        staged_bytes["litai/.literate/update-bases.json"] = _rewrite_update_bases(
            original_bytes[".literate/update-bases.json"],
            moved_files_set,
            migrated_unmodified_content,
        )

    # 5. Rewrite .literate/initialization-baseline.json.
    new_baseline_files: list[ProjectInitializationBaselineFile] = []
    seen_baseline_paths: set[str] = set()
    for item in baseline.files:
        if item.path == ".gitignore":
            new_path = "litai/.gitignore"
            content = created_files.get("litai/.gitignore", _FRAMEWORK_IGNORE)
            new_baseline_files.append(
                ProjectInitializationBaselineFile(
                    new_path,
                    len(content),
                    ContentIdentity(HashAlgorithm.SHA256, _sha256_bytes(content)),
                )
            )
            seen_baseline_paths.add(new_path)
            continue
        new_path = f"litai/{item.path}" if item.path in moved_files_set else item.path
        if new_path in migrated_unmodified_content:
            content = migrated_unmodified_content[new_path]
            new_baseline_files.append(
                ProjectInitializationBaselineFile(
                    new_path,
                    len(content),
                    ContentIdentity(HashAlgorithm.SHA256, _sha256_bytes(content)),
                )
            )
        else:
            new_baseline_files.append(
                ProjectInitializationBaselineFile(new_path, item.size, item.identity)
            )
        seen_baseline_paths.add(new_path)
    if "litai/.gitignore" not in seen_baseline_paths:
        content = created_files["litai/.gitignore"]
        new_baseline_files.append(
            ProjectInitializationBaselineFile(
                "litai/.gitignore",
                len(content),
                ContentIdentity(HashAlgorithm.SHA256, _sha256_bytes(content)),
            )
        )
    new_baseline = ProjectInitializationBaseline(
        origin_identity=baseline.origin_identity,
        template_protocol=baseline.template_protocol,
        files=tuple(sorted(new_baseline_files, key=lambda row: row.path)),
        profile=baseline.profile,
    )
    staged_bytes["litai/.literate/initialization-baseline.json"] = (
        canonical_json_bytes(new_baseline.to_dict()) + b"\n"
    )

    moves_report = [
        {
            "source": rel,
            "destination": f"litai/{rel}",
            "original_sha256": _sha256_uri(original_bytes[rel]),
            "migrated_sha256": _sha256_uri(staged_bytes[f"litai/{rel}"]),
            "rewritten": staged_bytes[f"litai/{rel}"] != original_bytes[rel],
        }
        for rel in sorted(moved_files_set)
    ]

    plan_body: dict[str, Any] = {
        "schema": DERIVED_MIGRATION_SCHEMA,
        "project": str(root),
        "project_id": definition.project_id,
        "framework_directory": "litai",
        "moves": moves_report,
        "directories": [f"litai/{d}" for d in sorted(moved_dirs_set)],
        "root_edits": [root_edits[k] for k in sorted(root_edits)],
        "created": sorted(created_files),
        "applicable": True,
        "writes": False,
    }
    plan_body["plan_identity"] = canonical_identity(plan_body).uri

    bundle = {
        "moved_files": sorted(moved_files_set),
        "moved_dirs": sorted(moved_dirs_set),
        "original_bytes": original_bytes,
        "original_modes": original_modes,
        "staged_bytes": staged_bytes,
        "root_edit_bytes": root_edit_bytes,
        "created_files": created_files,
        "had_authority_review": (
            root / "docs" / "architecture" / "design-traceability.md"
        ).is_file(),
    }
    return root, plan_body, bundle


def plan_derived_layout_migration(selected: Path) -> dict[str, Any]:
    """Compute a read-only, deterministic full-containment migration plan."""
    _root, plan, _bundle = _prepare_migration_bundle(selected)
    return plan


def _remove_empty_dirs_bottom_up(root: Path, rel_dirs: list[str]) -> list[str]:
    removed: list[str] = []
    ordered = sorted(rel_dirs, key=lambda item: (-len(PurePosixPath(item).parts), item))
    for rel in ordered:
        candidate = root.joinpath(*PurePosixPath(rel).parts)
        if not candidate.is_dir() or candidate.is_symlink():
            continue
        try:
            if not any(candidate.iterdir()):
                candidate.rmdir()
                removed.append(rel)
        except OSError:
            continue
    return removed


def apply_derived_layout_migration(
    selected: Path,
    expected: str,
    *,
    acknowledge: bool,
    fault_hook: Callable[[str, Path], None] | None = None,
    retain_journal: bool = False,
) -> dict[str, Any]:
    """Execute the transactional journaled migration into `<project>/litai/`."""
    if not acknowledge:
        _fail("acknowledgement_required", "acknowledge the exact migration plan")
    snapshot = ProjectConfigurationStore.discover(selected)
    if snapshot is None:
        _fail("migration_profile", "no canonical legacy project is discoverable")
    root = snapshot.root
    with ProjectConfigurationStore.layout_lock(root):
        root, plan, bundle = _prepare_migration_bundle(root)
        if plan["plan_identity"] != expected:
            _fail("plan_stale", "migration inputs changed after planning")

        journal = _journal_dir(root)
        if os.path.lexists(journal):
            _fail(
                "dirty_state",
                "interrupted layout migration journal is present; run "
                "`litai project layout recover`",
            )
        staged_root = journal / "staged"
        backups_root = journal / "backups"
        originals_root = journal / "originals"

        journal.mkdir(mode=0o700, exist_ok=False)
        staged_root.mkdir()
        backups_root.mkdir()
        originals_root.mkdir()

        is_cleanup = bundle.get("mode") == "containment-cleanup"
        litai_backups_root = journal / "litai_backups"
        if is_cleanup:
            litai_backups_root.mkdir()
            for dest_rel, (old_bytes, _new_bytes, mode) in bundle.get(
                "preexisting_litai_updates", {}
            ).items():
                _atomic_write_bytes(
                    litai_backups_root.joinpath(*PurePosixPath(dest_rel).parts),
                    old_bytes,
                    mode=mode,
                )

        # Stage all empty + populated directories under staged/.
        for rel_dir in bundle["moved_dirs"]:
            staged_root.joinpath(*PurePosixPath(rel_dir).parts).mkdir(
                parents=True, exist_ok=True
            )
        for dest_rel, content in bundle["staged_bytes"].items():
            inner_rel = dest_rel.removeprefix("litai/")
            mode = bundle["original_modes"].get(inner_rel)
            _atomic_write_bytes(
                staged_root.joinpath(*PurePosixPath(inner_rel).parts),
                content,
                mode=mode,
            )
        for delegate, (orig, _edited, mode) in bundle["root_edit_bytes"].items():
            _atomic_write_bytes(
                backups_root.joinpath(*PurePosixPath(delegate).parts),
                orig,
                mode=mode,
            )

        journal_record: dict[str, Any] = {
            "schema": DERIVED_JOURNAL_SCHEMA,
            "mode": bundle.get("mode", "full-migration"),
            "plan_identity": plan["plan_identity"],
            "project_root": str(root),
            "state": "in_progress",
            "moves": plan["moves"],
            "directories": bundle["moved_dirs"],
            "root_edits": plan["root_edits"],
            "created": plan["created"],
            "expected_litai_files": sorted(bundle["staged_bytes"]),
            "preexisting_litai_updates": sorted(
                bundle.get("preexisting_litai_updates", {})
            ),
            "plan": plan,
        }
        _atomic_write_bytes(
            journal / "journal.json",
            canonical_json_bytes(journal_record) + b"\n",
        )

        try:
            # Phase A: Publish into litai/ (atomic directory rename for full
            # migration; bounded additive publication for containment cleanup).
            if fault_hook is not None:
                fault_hook("before_publish_litai", journal)
            litai_target = root / "litai"
            if is_cleanup:
                for dest_rel, content in bundle["staged_bytes"].items():
                    dest_path = root.joinpath(*PurePosixPath(dest_rel).parts)
                    if os.path.lexists(dest_path):
                        _fail(
                            "target_occupied",
                            f"destination {dest_rel} appeared before publication",
                        )
                    inner_rel = dest_rel.removeprefix("litai/")
                    _atomic_write_bytes(
                        dest_path,
                        content,
                        mode=bundle["original_modes"].get(inner_rel),
                    )
                for dest_rel, (_old, new_bytes, mode) in bundle.get(
                    "preexisting_litai_updates", {}
                ).items():
                    _atomic_write_bytes(
                        root.joinpath(*PurePosixPath(dest_rel).parts),
                        new_bytes,
                        mode=mode,
                    )
            else:
                if os.path.lexists(litai_target):
                    _fail(
                        "target_occupied",
                        "destination litai/ appeared before publication",
                    )
                os.rename(staged_root, litai_target)
            if fault_hook is not None:
                fault_hook("after_publish_litai", journal)

            # Phase B: Update root delegates (backups live in journal/backups).
            for delegate, (_orig, edited, mode) in bundle["root_edit_bytes"].items():
                _atomic_write_bytes(
                    root.joinpath(*PurePosixPath(delegate).parts),
                    edited,
                    mode=mode,
                )
            if fault_hook is not None:
                fault_hook("after_root_edits", journal)

            # Phase C: Move legacy root framework files into journal/originals/.
            for index, rel in enumerate(bundle["moved_files"]):
                src = root.joinpath(*PurePosixPath(rel).parts)
                dst = originals_root.joinpath(*PurePosixPath(rel).parts)
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, dst)
                if fault_hook is not None and index == 0:
                    fault_hook("mid_move_originals", journal)

            _remove_empty_dirs_bottom_up(root, bundle["moved_dirs"])

            # Phase D: Post-flight verification & authority review refresh.
            if fault_hook is not None:
                fault_hook("before_commit", journal)
            reloaded = ProjectConfigurationStore(root).read()
            if reloaded.manifest_path != root / "litai" / PROJECT_FILENAME:
                _fail(
                    "recovery_conflict",
                    "contained litai/literate.project.json did not become canonical",
                )
            if bundle["had_authority_review"]:
                _refresh_migrated_authority_review(root)
            _renew_migrated_component_locks(root)

            # Phase E: Refresh expected litai files after Phase D hooks and
            # either retain the journal for an enclosing `litai update --apply`
            # transaction or commit and remove it cleanly.
            if not is_cleanup:
                journal_record["expected_litai_files"] = sorted(
                    item.relative_to(root).as_posix()
                    for item in (root / "litai").rglob("*")
                    if item.is_file() and not item.is_symlink()
                )
            if retain_journal:
                journal_record["state"] = "staged_for_update"
                _atomic_write_bytes(
                    journal / "journal.json",
                    canonical_json_bytes(journal_record) + b"\n",
                )
            else:
                journal_record["state"] = "completed"
                _atomic_write_bytes(
                    journal / "journal.json",
                    canonical_json_bytes(journal_record) + b"\n",
                )
                shutil.rmtree(journal)
        except BaseException as exc:
            if isinstance(exc, ProjectLayoutPlanError):
                suffix = exc.code.removeprefix("project.layout.")
                raise ProjectLayoutPlanError(
                    suffix,
                    f"{exc.message} (journal retained; run `litai project layout "
                    f"recover --project {root} --acknowledge --plan-identity "
                    f"{expected}`)",
                ) from exc
            raise ProjectLayoutPlanError(
                "migration_interrupted",
                f"{exc} (journal retained; run `litai project layout recover "
                f"--project {root} --acknowledge --plan-identity {expected}`)",
            ) from exc

    return {
        **plan,
        "writes": True,
        "applied": True,
    }


def _renew_migrated_component_locks(root: Path) -> None:
    """Renew committed Component locks through their resolver after migration."""
    from literate_ai.adapters.component_lock_application import (
        ProjectComponentLockSetError,
        project_component_roots,
        update_component_lock,
    )
    from literate_ai.projects import load_project

    try:
        project = load_project(root)
        roots = project_component_roots(project)
    except (ProjectError, ProjectComponentLockSetError):
        return
    for component in roots:
        lock_path = component / "component.lock.json"
        if not lock_path.is_file() or lock_path.is_symlink():
            continue
        try:
            raw = json.loads(lock_path.read_text(encoding="utf-8"))
            target_name = str(raw.get("target_name") or "host")
            update_component_lock(
                component,
                target_name=target_name,
                flavor_selectors=project.flavor_selectors_for(component, ()),
                flavor_roots=(),
            )
        except Exception:
            continue


def _refresh_migrated_authority_review(root: Path) -> None:
    """Refresh the migrated project's authority review stamp if one was present."""
    from literate_ai.adapters.project_initialization import (
        DEFAULT_AUTHORITY_REVIEW_DOCUMENT,
        INITIALIZATION_BASELINE_FILE,
        FilesystemProjectInitializationAdapter,
    )
    from literate_ai.adapters.project_validation import (
        FilesystemProjectValidationAdapter,
    )
    from literate_ai.adapters.update_merge import UpdateBases

    doc_rel = f"litai/{DEFAULT_AUTHORITY_REVIEW_DOCUMENT}"
    doc_path = root.joinpath(*PurePosixPath(doc_rel).parts)
    if not doc_path.is_file():
        return
    try:
        validation = FilesystemProjectValidationAdapter().validate(
            root, require_authority_review=False, include_test_receipt=False
        )
        review = validation.get("authority_review")
        if not isinstance(review, dict):
            return
        if review.get("state") == "current":
            return
        before_doc = doc_path.read_bytes()
        FilesystemProjectInitializationAdapter()._record_authority_review(
            root, review, document=doc_rel
        )
        after_doc = doc_path.read_bytes()
        if after_doc == before_doc:
            return
        # Keep baseline and update-bases aligned with the refreshed authority review.
        baseline_path = root / "litai" / INITIALIZATION_BASELINE_FILE
        if baseline_path.is_file():
            baseline = ProjectInitializationBaseline.from_dict(
                json.loads(baseline_path.read_text(encoding="utf-8"))
            )
            new_files = tuple(
                ProjectInitializationBaselineFile(
                    doc_rel,
                    len(after_doc),
                    ContentIdentity(HashAlgorithm.SHA256, _sha256_bytes(after_doc)),
                )
                if item.path == doc_rel
                else item
                for item in baseline.files
            )
            updated_baseline = ProjectInitializationBaseline(
                origin_identity=baseline.origin_identity,
                template_protocol=baseline.template_protocol,
                files=new_files,
                profile=baseline.profile,
            )
            _atomic_write_bytes(
                baseline_path,
                canonical_json_bytes(updated_baseline.to_dict()) + b"\n",
            )
        bases = UpdateBases(root)
        bases.advance("framework", doc_rel, after_doc)
        bases.write()
    except Exception:
        # Never corrupt a completed migration if optional review refresh cannot run.
        return


def recover_derived_layout_migration(
    selected: Path,
    expected: str | None = None,
    *,
    acknowledge: bool,
) -> dict[str, Any]:
    """Roll back an interrupted derived-project migration from its durable journal."""
    if not acknowledge:
        _fail("acknowledgement_required", "acknowledge rollback of the exact migration")
    root = Path(selected).resolve()
    require_safe_directory(root)
    journal = _journal_dir(root)
    journal_file = journal / "journal.json"
    if not journal_file.is_file() or journal.is_symlink() or journal_file.is_symlink():
        _fail(
            "journal_missing", "no interrupted derived layout migration journal exists"
        )

    with ProjectConfigurationStore.layout_lock(root):
        try:
            record = json.loads(journal_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _fail("journal_invalid", f"migration journal is unreadable: {exc}")
        if record.get("schema") != DERIVED_JOURNAL_SCHEMA:
            _fail("journal_invalid", "unsupported derived migration journal schema")
        if record.get("project_root") != str(root):
            _fail("recovery_conflict", "migration journal belongs to another directory")
        plan_identity = str(record.get("plan_identity", ""))
        if expected is not None and plan_identity != expected:
            _fail(
                "plan_stale", "recovery plan identity does not match retained journal"
            )

        # Verify no unknown foreign files were placed inside litai/ after interruption.
        is_cleanup = record.get("mode") == "containment-cleanup"
        litai_dir = root / "litai"
        expected_litai = set(record.get("expected_litai_files", ()))
        if not is_cleanup and os.path.lexists(litai_dir):
            st = os.lstat(litai_dir)
            if stat_is_link_or_reparse(st) or not stat.S_ISDIR(st.st_mode):
                _fail(
                    "recovery_conflict",
                    "litai/ is no longer a regular directory during recovery",
                )
            for item in litai_dir.rglob("*"):
                if item.is_symlink():
                    _fail(
                        "recovery_conflict",
                        f"unexpected symlink inside litai/ during recovery: "
                        f"{item.relative_to(root).as_posix()}",
                    )
                if item.is_file():
                    rel = item.relative_to(root).as_posix()
                    if rel not in expected_litai:
                        _fail(
                            "recovery_conflict",
                            "foreign file inside litai/ refuses destructive recovery: "
                            f"{rel}",
                        )

        # Pre-check every restore target before mutating any file on disk.
        originals_root = journal / "originals"
        if originals_root.is_dir():
            for move in record.get("moves", ()):
                rel = move["source"]
                backup = originals_root.joinpath(*PurePosixPath(rel).parts)
                if not backup.is_file():
                    continue
                target = root.joinpath(*PurePosixPath(rel).parts)
                if os.path.lexists(target):
                    st = os.lstat(target)
                    if (
                        stat_is_link_or_reparse(st)
                        or not stat.S_ISREG(st.st_mode)
                        or target.read_bytes() != backup.read_bytes()
                    ):
                        _fail(
                            "recovery_conflict",
                            "foreign file at restore target refuses destructive "
                            f"recovery: {rel}",
                        )

        # 1. Restore every moved original directory and file from journal/originals/.
        for rel_dir in record.get("directories", ()):
            root.joinpath(*PurePosixPath(rel_dir).parts).mkdir(
                parents=True, exist_ok=True
            )
        restored_files: list[str] = []
        if originals_root.is_dir():
            for move in record.get("moves", ()):
                rel = move["source"]
                backup = originals_root.joinpath(*PurePosixPath(rel).parts)
                if not backup.is_file():
                    continue
                target = root.joinpath(*PurePosixPath(rel).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, target)
                restored_files.append(rel)

        # 2. Restore every edited root delegate from journal/backups/.
        backups_root = journal / "backups"
        restored_delegates: list[str] = []
        if backups_root.is_dir():
            for edit in record.get("root_edits", ()):
                rel = edit["path"]
                backup = backups_root.joinpath(*PurePosixPath(rel).parts)
                if not backup.is_file():
                    continue
                target = root.joinpath(*PurePosixPath(rel).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                mode = stat.S_IMODE(os.lstat(backup).st_mode)
                _atomic_write_bytes(target, backup.read_bytes(), mode=mode)
                restored_delegates.append(rel)

        # 3. Undo litai/ mutations cleanly.
        if is_cleanup:
            for dest_rel in expected_litai:
                dest_path = root.joinpath(*PurePosixPath(dest_rel).parts)
                if dest_path.is_file() and not dest_path.is_symlink():
                    dest_path.unlink(missing_ok=True)
            _remove_empty_dirs_bottom_up(
                root, [f"litai/{d}" for d in record.get("directories", ())]
            )
            litai_backups_root = journal / "litai_backups"
            for dest_rel in record.get("preexisting_litai_updates", ()):
                backup = litai_backups_root.joinpath(*PurePosixPath(dest_rel).parts)
                if backup.is_file():
                    target = root.joinpath(*PurePosixPath(dest_rel).parts)
                    mode = stat.S_IMODE(os.lstat(backup).st_mode)
                    _atomic_write_bytes(target, backup.read_bytes(), mode=mode)
        elif litai_dir.is_dir():
            shutil.rmtree(litai_dir)

        # 4. Remove journal once rollback is complete.
        shutil.rmtree(journal)

    return {
        **record.get("plan", {}),
        "writes": True,
        "rolled_back": True,
        "restored_files": sorted(restored_files),
        "restored_delegates": sorted(restored_delegates),
    }


def commit_derived_layout_migration_journal(selected: Path, expected: str) -> None:
    """Finalize and remove a journal retained for an enclosing update transaction."""
    root = Path(selected).resolve()
    require_safe_directory(root)
    journal = _journal_dir(root)
    journal_file = journal / "journal.json"
    if not journal_file.is_file() or journal.is_symlink() or journal_file.is_symlink():
        _fail("journal_missing", "no staged derived layout migration journal exists")
    with ProjectConfigurationStore.layout_lock(root):
        try:
            record = json.loads(journal_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _fail("journal_invalid", f"migration journal is unreadable: {exc}")
        if record.get("schema") != DERIVED_JOURNAL_SCHEMA:
            _fail("journal_invalid", "unsupported derived migration journal schema")
        if record.get("project_root") != str(root):
            _fail("recovery_conflict", "migration journal belongs to another directory")
        if str(record.get("plan_identity", "")) != expected:
            _fail("plan_stale", "staged migration journal does not match plan identity")
        record["state"] = "completed"
        _atomic_write_bytes(
            journal_file,
            canonical_json_bytes(record) + b"\n",
        )
        shutil.rmtree(journal)


def rollback_derived_layout_migration_journal(
    selected: Path, expected: str
) -> dict[str, Any]:
    """Roll back a staged derived layout migration after an enclosing update fails.

    Because the enclosing `litai update --apply` transaction created `litai/`
    in-process (after verifying `litai/` did not exist), rolling back restores
    every original file and root delegate from the retained journal and removes
    the newly created `litai/` tree and journal so the repository returns clean.
    """
    root = Path(selected).resolve()
    require_safe_directory(root)
    journal = _journal_dir(root)
    journal_file = journal / "journal.json"
    if not journal_file.is_file() or journal.is_symlink() or journal_file.is_symlink():
        _fail("journal_missing", "no staged derived layout migration journal exists")
    with ProjectConfigurationStore.layout_lock(root):
        try:
            record = json.loads(journal_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _fail("journal_invalid", f"migration journal is unreadable: {exc}")
        if record.get("schema") != DERIVED_JOURNAL_SCHEMA:
            _fail("journal_invalid", "unsupported derived migration journal schema")
        if record.get("project_root") != str(root):
            _fail("recovery_conflict", "migration journal belongs to another directory")
        if str(record.get("plan_identity", "")) != expected:
            _fail("plan_stale", "staged migration journal does not match plan identity")
        if record.get("state") != "staged_for_update":
            _fail(
                "recovery_conflict",
                "migration journal is not staged for an active update rollback",
            )
        litai_dir = root / "litai"
        if os.path.lexists(litai_dir):
            st = os.lstat(litai_dir)
            if stat_is_link_or_reparse(st) or not stat.S_ISDIR(st.st_mode):
                _fail(
                    "recovery_conflict",
                    "litai/ is no longer a regular directory during rollback",
                )
        originals_root = journal / "originals"
        if originals_root.is_dir():
            for move in record.get("moves", ()):
                rel = move["source"]
                backup = originals_root.joinpath(*PurePosixPath(rel).parts)
                if not backup.is_file():
                    continue
                target = root.joinpath(*PurePosixPath(rel).parts)
                if os.path.lexists(target):
                    st = os.lstat(target)
                    if (
                        stat_is_link_or_reparse(st)
                        or not stat.S_ISREG(st.st_mode)
                        or target.read_bytes() != backup.read_bytes()
                    ):
                        _fail(
                            "recovery_conflict",
                            f"foreign file at restore target refuses rollback: {rel}",
                        )
        for rel_dir in record.get("directories", ()):
            root.joinpath(*PurePosixPath(rel_dir).parts).mkdir(
                parents=True, exist_ok=True
            )
        restored_files: list[str] = []
        if originals_root.is_dir():
            for move in record.get("moves", ()):
                rel = move["source"]
                backup = originals_root.joinpath(*PurePosixPath(rel).parts)
                if not backup.is_file():
                    continue
                target = root.joinpath(*PurePosixPath(rel).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(backup, target)
                restored_files.append(rel)
        backups_root = journal / "backups"
        restored_delegates: list[str] = []
        if backups_root.is_dir():
            for edit in record.get("root_edits", ()):
                rel = edit["path"]
                backup = backups_root.joinpath(*PurePosixPath(rel).parts)
                if not backup.is_file():
                    continue
                target = root.joinpath(*PurePosixPath(rel).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                mode = stat.S_IMODE(os.lstat(backup).st_mode)
                _atomic_write_bytes(target, backup.read_bytes(), mode=mode)
                restored_delegates.append(rel)
        if record.get("mode") == "containment-cleanup":
            for dest_rel in record.get("expected_litai_files", ()):
                dest_path = root.joinpath(*PurePosixPath(dest_rel).parts)
                if dest_path.is_file() and not dest_path.is_symlink():
                    dest_path.unlink(missing_ok=True)
            _remove_empty_dirs_bottom_up(
                root, [f"litai/{d}" for d in record.get("directories", ())]
            )
            litai_backups_root = journal / "litai_backups"
            for dest_rel in record.get("preexisting_litai_updates", ()):
                backup = litai_backups_root.joinpath(*PurePosixPath(dest_rel).parts)
                if backup.is_file():
                    target = root.joinpath(*PurePosixPath(dest_rel).parts)
                    mode = stat.S_IMODE(os.lstat(backup).st_mode)
                    _atomic_write_bytes(target, backup.read_bytes(), mode=mode)
        elif litai_dir.is_dir():
            shutil.rmtree(litai_dir)
        shutil.rmtree(journal)
    return {
        **record.get("plan", {}),
        "writes": True,
        "rolled_back": True,
        "restored_files": sorted(restored_files),
        "restored_delegates": sorted(restored_delegates),
    }


__all__ = [
    "DERIVED_JOURNAL_DIRNAME",
    "DERIVED_JOURNAL_SCHEMA",
    "DERIVED_MIGRATION_SCHEMA",
    "apply_derived_layout_migration",
    "commit_derived_layout_migration_journal",
    "has_derived_migration_journal",
    "has_stray_top_level_litai_files",
    "is_legacy_derived_root_project",
    "plan_derived_layout_migration",
    "recover_derived_layout_migration",
    "rollback_derived_layout_migration_journal",
]
