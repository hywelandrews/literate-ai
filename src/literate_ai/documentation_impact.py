"""Code / feature / bug -> documentation impact engine and scoped docs checker.

Combines three complementary signals:
1. Explicit glob rules from ``docs/impact-map.json`` (or inline
   ``literate.project.json#documentation_impact``).
2. Automatic reverse-reference lookup across Markdown documentation and
   ``design-traceability.md`` (citing changed file paths, schema IDs, or CLI
   subcommands).
3. Direct ``.md`` edits plus their 1-hop incoming and outgoing link neighbors
   from ``validate_documentation_graph()`` so renamed headings or broken
   cross-links are always caught.

Also flags unmapped public-surface additions (CLI dispatch commands, v2
schemas, and Flavors not covered by any impact-map rule) as structured
advisories.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit

from literate_ai.documentation import (
    DocumentationError,
    extract_markdown_links,
    validate_documentation_graph,
)
from literate_ai.projects import (
    DEFAULT_MAXIMUM_DOCUMENTATION_FILE_BYTES,
    DEFAULT_MAXIMUM_DOCUMENTATION_FILES,
    DEFAULT_MAXIMUM_DOCUMENTATION_TOTAL_BYTES,
    LoadedProject,
    PinnedInputClosure,
    ProjectError,
    discover_project,
    documentation_files,
)

DOCUMENTATION_IMPACT_MAP_SCHEMA = "urn:literate-ai:schema:v2:documentation-impact-map"
DOCUMENTATION_IMPACT_REPORT_SCHEMA = "literate-ai/documentation-impact-report@1"
DOCUMENTATION_CHECK_REPORT_SCHEMA = "literate-ai/documentation-check-report@1"
DEFAULT_IMPACT_MAP_RELATIVE_PATH = "docs/impact-map.json"
_VALID_ENTRY_KINDS = frozenset({"subsystem", "feature", "bug-surface", "cli-command"})
_ENTRY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_SCHEMA_ID_RE = re.compile(
    r"(?:urn:literate-ai:schema:[^\s`\"')]+|literate-ai/[a-z0-9._-]+@\d+)"
)


class DocumentationImpactError(ValueError):
    """Structured error raised for invalid impact maps or documentation checks."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a POSIX glob supporting ``**``, ``*``, and ``?`` to a regex."""

    normalized = pattern.replace("\\", "/").removeprefix("./")
    parts: list[str] = []
    index = 0
    length = len(normalized)
    while index < length:
        char = normalized[index]
        if char == "*":
            if index + 1 < length and normalized[index + 1] == "*":
                if index + 2 < length and normalized[index + 2] == "/":
                    parts.append("(?:.*/)?")
                    index += 3
                    continue
                parts.append(".*")
                index += 2
                continue
            parts.append("[^/]*")
            index += 1
        elif char == "?":
            parts.append("[^/]")
            index += 1
        elif char == "[":
            end = normalized.find("]", index + 1)
            if end == -1:
                parts.append(re.escape(char))
                index += 1
            else:
                parts.append(normalized[index : end + 1])
                index = end + 1
        else:
            parts.append(re.escape(char))
            index += 1
    try:
        return re.compile("".join(parts), re.DOTALL)
    except re.error as exc:
        raise DocumentationImpactError(
            "docs.impact_map_invalid", f"invalid glob {pattern!r}: {exc}"
        ) from exc


def glob_matches(path: str, pattern: str) -> bool:
    """Return True iff POSIX relative ``path`` matches glob ``pattern``."""

    return bool(_glob_to_regex(pattern).fullmatch(path.removeprefix("./")))


def validate_impact_map(document: Any, *, source: str = "impact-map") -> dict[str, Any]:
    """Validate one v2 documentation impact map document and return normalized copy."""

    if not isinstance(document, dict):
        raise DocumentationImpactError(
            "docs.impact_map_invalid", f"{source} must be a JSON object"
        )
    allowed_top = {"schema", "version", "entries", "ignore_public_surfaces"}
    unknown_top = set(document) - allowed_top
    if unknown_top:
        raise DocumentationImpactError(
            "docs.impact_map_invalid",
            f"{source} has unknown keys: {', '.join(sorted(unknown_top))}",
        )
    if document.get("schema") != DOCUMENTATION_IMPACT_MAP_SCHEMA:
        raise DocumentationImpactError(
            "docs.impact_map_invalid",
            f"{source}.schema must be {DOCUMENTATION_IMPACT_MAP_SCHEMA!r}",
        )
    version = document.get("version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise DocumentationImpactError(
            "docs.impact_map_invalid", f"{source}.version must be an integer >= 1"
        )
    ignore = document.get("ignore_public_surfaces", [])
    if (
        not isinstance(ignore, list)
        or any(not isinstance(item, str) or not item for item in ignore)
        or len(set(ignore)) != len(ignore)
    ):
        raise DocumentationImpactError(
            "docs.impact_map_invalid",
            f"{source}.ignore_public_surfaces must be unique non-empty strings",
        )
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list) or len(raw_entries) > 1024:
        raise DocumentationImpactError(
            "docs.impact_map_invalid",
            f"{source}.entries must be a list of at most 1024 rules",
        )
    seen_ids: set[str] = set()
    normalized_entries: list[dict[str, Any]] = []
    allowed_entry_keys = {
        "id",
        "kind",
        "description",
        "code_globs",
        "docs",
        "roadmap_ids",
        "conference_site_relevant",
    }
    for idx, entry in enumerate(raw_entries):
        if not isinstance(entry, dict):
            raise DocumentationImpactError(
                "docs.impact_map_invalid", f"{source}.entries[{idx}] must be an object"
            )
        unknown = set(entry) - allowed_entry_keys
        if unknown:
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"{source}.entries[{idx}] has unknown keys: "
                f"{', '.join(sorted(unknown))}",
            )
        entry_id = entry.get("id")
        if not isinstance(entry_id, str) or not _ENTRY_ID_RE.match(entry_id):
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"{source}.entries[{idx}].id must match {_ENTRY_ID_RE.pattern}",
            )
        if entry_id in seen_ids:
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"{source} repeats entry id {entry_id!r}",
            )
        seen_ids.add(entry_id)
        kind = entry.get("kind")
        if kind not in _VALID_ENTRY_KINDS:
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"{source}.entries[{idx}].kind must be one of "
                f"{sorted(_VALID_ENTRY_KINDS)}",
            )
        for list_field in ("code_globs", "docs"):
            items = entry.get(list_field)
            if (
                not isinstance(items, list)
                or not items
                or any(not isinstance(item, str) or not item for item in items)
                or len(set(items)) != len(items)
            ):
                raise DocumentationImpactError(
                    "docs.impact_map_invalid",
                    f"{source}.entries[{idx}].{list_field} must be a non-empty "
                    "list of unique strings",
                )
            for pattern in items:
                if list_field == "docs":
                    normalized_doc = pattern.replace("\\", "/")
                    parts = PurePosixPath(normalized_doc).parts
                    if (
                        normalized_doc.startswith("/")
                        or ".." in parts
                        or pattern.startswith("~")
                    ):
                        raise DocumentationImpactError(
                            "docs.impact_map_invalid",
                            f"{source}.entries[{idx}].docs contains invalid path "
                            f"{pattern!r}",
                        )
                try:
                    _glob_to_regex(pattern)
                except DocumentationImpactError as exc:
                    raise DocumentationImpactError(
                        exc.code, f"{source}.entries[{idx}].{list_field}: {exc.message}"
                    ) from exc
        roadmap_ids = entry.get("roadmap_ids", [])
        if (
            not isinstance(roadmap_ids, list)
            or any(not isinstance(item, str) or not item for item in roadmap_ids)
            or len(set(roadmap_ids)) != len(roadmap_ids)
        ):
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"{source}.entries[{idx}].roadmap_ids must be unique non-empty strings",
            )
        conference = entry.get("conference_site_relevant", False)
        if not isinstance(conference, bool):
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"{source}.entries[{idx}].conference_site_relevant must be a boolean",
            )
        normalized: dict[str, Any] = {
            "id": entry_id,
            "kind": kind,
            "code_globs": list(entry["code_globs"]),
            "docs": list(entry["docs"]),
            "roadmap_ids": list(roadmap_ids),
            "conference_site_relevant": conference,
        }
        if "description" in entry:
            desc = entry["description"]
            if not isinstance(desc, str) or not desc.strip():
                raise DocumentationImpactError(
                    "docs.impact_map_invalid",
                    f"{source}.entries[{idx}].description must be a non-empty string",
                )
            normalized["description"] = desc
        normalized_entries.append(normalized)
    return {
        "schema": DOCUMENTATION_IMPACT_MAP_SCHEMA,
        "version": version,
        "entries": normalized_entries,
        "ignore_public_surfaces": list(ignore),
    }


def _resolve_project_context(path: Path):
    target = Path(path).resolve()
    project = discover_project(target)
    if project is not None:
        return project.root, project
    return target, None


def load_documentation_impact_map(
    project_path: Path,
) -> tuple[dict[str, Any] | None, str | None]:
    """Load and validate the project documentation impact map if configured."""

    root, project = _resolve_project_context(project_path)
    configured = (
        project.definition.documentation_impact if project is not None else None
    )
    if isinstance(configured, dict):
        return (
            validate_impact_map(
                configured, source="literate.project.json#documentation_impact"
            ),
            "literate.project.json#documentation_impact",
        )
    if isinstance(configured, str):
        candidate = (root / configured).resolve()
        if not candidate.is_relative_to(root):
            raise DocumentationImpactError(
                "docs.impact_map_escape",
                f"documentation_impact path escapes project root: {configured}",
            )
        if not candidate.is_file():
            raise DocumentationImpactError(
                "docs.impact_map_missing",
                f"configured documentation_impact file does not exist: {configured}",
            )
        try:
            raw = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise DocumentationImpactError(
                "docs.impact_map_invalid",
                f"could not parse {configured}: {exc}",
            ) from exc
        return validate_impact_map(raw, source=configured), configured

    for default_rel in (
        DEFAULT_IMPACT_MAP_RELATIVE_PATH,
        f"litai/{DEFAULT_IMPACT_MAP_RELATIVE_PATH}",
    ):
        candidate = (root / default_rel).resolve()
        if candidate.is_file() and candidate.is_relative_to(root):
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise DocumentationImpactError(
                    "docs.impact_map_invalid",
                    f"could not parse {default_rel}: {exc}",
                ) from exc
            return validate_impact_map(raw, source=default_rel), default_rel
    return None, None


def _normalize_relative_file(raw: str, *, root: Path) -> str:
    candidate = Path(raw)
    if candidate.is_absolute() and candidate.is_relative_to(root):
        candidate = candidate.relative_to(root)
    if candidate.anchor or not candidate.parts or ".." in candidate.parts:
        raise DocumentationImpactError(
            "docs.changed_file_invalid",
            f"changed file must be within the project: {raw!r}",
        )
    return candidate.as_posix()


def discover_changed_files(
    project_path: Path,
    *,
    base_ref: str | None = None,
    explicit_files: Sequence[str] = (),
) -> tuple[str, ...]:
    """Return sorted project-relative paths from explicit args or Git.

    An explicit base adds the committed diff from the merge base to HEAD.
    Without a base, report local changes or fall back to HEAD's first-parent
    diff when there are no local changes.
    """

    root, _ = _resolve_project_context(project_path)
    if explicit_files:
        normalized = {
            _normalize_relative_file(item, root=root) for item in explicit_files if item
        }
        return tuple(sorted(normalized))
    git = shutil.which("git")
    if git is None:
        if base_ref is not None:
            raise DocumentationImpactError(
                "docs.git_failed", f"Git is required to evaluate base {base_ref!r}"
            )
        return ()

    def _run_git(
        *args: str,
        error_code: str = "docs.git_failed",
        allow_failure: int | None = None,
        allow_no_repository: bool = False,
    ) -> bytes:
        try:
            completed = subprocess.run(
                (git, *args),
                cwd=root,
                capture_output=True,
                check=False,
                env={**os.environ, "LC_ALL": "C"} if allow_no_repository else None,
            )
        except OSError as exc:
            raise DocumentationImpactError(
                error_code, f"could not run Git: {exc}"
            ) from exc
        if completed.returncode == allow_failure or (
            allow_no_repository
            and completed.returncode == 128
            and completed.stderr.startswith(b"fatal: not a git repository")
        ):
            return b""
        if completed.returncode:
            detail = os.fsdecode(completed.stderr).strip()
            raise DocumentationImpactError(
                error_code,
                f"git {' '.join(args)} failed: {detail or completed.returncode}",
            )
        return completed.stdout

    def _git_paths(*args: str) -> set[str]:
        return {os.fsdecode(path) for path in _run_git(*args).split(b"\0") if path}

    # Source archives are valid documentation inputs for local use. Once Git
    # discovery is active, an unsuccessful diff is not an empty diff.
    if base_ref is None:
        inside = _run_git(
            "rev-parse", "--is-inside-work-tree", allow_no_repository=True
        )
        if inside.strip() != b"true":
            return ()

    # Disabling rename detection reports renames as deletion + addition so
    # rules covering either the old path or the new path are considered.
    diff = ("diff", "--no-renames", "--relative", "--name-only", "-z")
    changed: set[str] = set()
    if base_ref is not None:
        commit = _run_git(
            "rev-parse",
            "--verify",
            "--end-of-options",
            f"{base_ref}^{{commit}}",
            error_code="docs.git_base_invalid",
        )
        base = commit.decode("ascii").strip()
        changed.update(_git_paths(*diff, f"{base}...HEAD", "--"))

    changed.update(_git_paths(*diff, "--cached", "--"))
    changed.update(_git_paths(*diff, "--"))
    changed.update(_git_paths("ls-files", "-z", "--others", "--exclude-standard", "--"))
    if base_ref is None and not changed:
        # Root commits (and shallow history) may have no resolvable parent.
        parent = _run_git("rev-parse", "--verify", "--quiet", "HEAD^", allow_failure=1)
        if parent:
            previous = parent.decode("ascii").strip()
            changed.update(_git_paths(*diff, previous, "HEAD", "--"))
    return tuple(sorted(changed))


def _collect_project_docs(
    root: Path,
    project: LoadedProject | None,
) -> tuple[Path, dict[str, bytes], dict[str, bytes]]:
    """Collect bounded Markdown and assets without following documentation links."""

    agent_skill = project.agent_skill if project is not None else root / "SKILL.md"
    documents: dict[str, bytes] = {}
    assets: dict[str, bytes] = {}
    closure = PinnedInputClosure(
        maximum_files=DEFAULT_MAXIMUM_DOCUMENTATION_FILES,
        maximum_file_bytes=DEFAULT_MAXIMUM_DOCUMENTATION_FILE_BYTES,
        maximum_total_bytes=DEFAULT_MAXIMUM_DOCUMENTATION_TOTAL_BYTES,
    )
    try:
        paths = (
            documentation_files(project)
            if project is not None
            else (root / "docs").rglob("*")
        )
        for item in paths:
            if item.is_dir() and not item.is_symlink():
                continue
            rel = item.relative_to(root).as_posix()
            if "__pycache__" in PurePosixPath(rel).parts:
                continue
            raw = closure.pin(item, boundary=root, label=rel)
            if item.suffix.casefold() == ".md":
                documents[rel] = raw
            else:
                assets[rel] = raw
    except (OSError, ProjectError) as exc:
        raise DocumentationImpactError(
            "docs.documentation_unavailable", "could not read declared documentation"
        ) from exc
    return agent_skill, documents, assets


def _build_link_graph(
    root: Path,
    agent_skill: Path,
    documents: Mapping[str, bytes],
    assets: Mapping[str, bytes],
    framework_directory: str | None,
) -> tuple[
    dict[str, set[str]], dict[str, set[str]], dict[str, object] | None, str | None
]:
    """Build outgoing and incoming link maps via validate_documentation_graph."""

    outgoing: dict[str, set[str]] = defaultdict(set)
    incoming: dict[str, set[str]] = defaultdict(set)
    graph_result: dict[str, object] | None = None
    graph_error: str | None = None

    if documents and agent_skill.is_file():
        try:
            graph_result = validate_documentation_graph(
                project_root=root,
                agent_skill=agent_skill,
                documents=documents,
                assets=assets,
                framework_directory=framework_directory,
            )
            for link in graph_result.get("links", ()):  # type: ignore[union-attr]
                if not isinstance(link, dict) or link.get("remote"):
                    continue
                src = str(link["source"])
                dst = link.get("target")
                if isinstance(dst, str) and dst != src:
                    outgoing[src].add(dst)
                    incoming[dst].add(src)
            return outgoing, incoming, graph_result, None
        except DocumentationError as exc:
            graph_error = f"{exc.code}: {exc.message}"

    # Fallback: extract links best-effort so impact reporting still surfaces
    # 1-hop neighbors even while a doc edit has a broken link.
    sources: dict[str, str] = {}
    if agent_skill.is_file():
        try:
            rel_skill = agent_skill.resolve().relative_to(root).as_posix()
            sources[rel_skill] = agent_skill.read_text(encoding="utf-8")
        except (OSError, UnicodeError, ValueError):
            pass
    for rel, raw in documents.items():
        try:
            sources[rel] = raw.decode("utf-8")
        except UnicodeError:
            continue
    for src, text in sources.items():
        src_path = root.joinpath(*PurePosixPath(src).parts)
        try:
            links = extract_markdown_links(text)
        except DocumentationError:
            continue
        for link in links:
            try:
                split = urlsplit(link.destination.strip())
            except ValueError:
                continue
            if split.scheme or split.netloc:
                continue
            dest = unquote(split.path)
            if not dest:
                continue
            candidate = (src_path.parent / dest).resolve()
            if candidate.is_relative_to(root):
                target_rel = candidate.relative_to(root).as_posix()
                if target_rel != src:
                    outgoing[src].add(target_rel)
                    incoming[target_rel].add(src)
    return outgoing, incoming, graph_result, graph_error


def _extract_tokens_for_changed_file(root: Path, rel_path: str) -> set[str]:
    """Derive exact searchable reverse-reference tokens for one changed file."""

    tokens: set[str] = {rel_path}
    posix = PurePosixPath(rel_path)
    # Basename for meaningful code/schema modules (skip generic names).
    if posix.name not in {
        "__init__.py",
        "SKILL.md",
        "README.md",
        "Makefile",
        "index.json",
        "compatibility.json",
        "component.md",
        "flavor.md",
    }:
        tokens.add(posix.name)
    # Python dotted module name under src/literate_ai/...
    if rel_path.startswith("src/") and rel_path.endswith(".py"):
        module = rel_path[len("src/") : -len(".py")].replace("/", ".")
        if not module.endswith(".__init__"):
            tokens.add(module)
    # Schema $id URNs from changed schema files.
    full = root / rel_path
    if rel_path.endswith(".schema.json") and full.is_file():
        try:
            text = full.read_text(encoding="utf-8")
            tokens.update(_SCHEMA_ID_RE.findall(text))
        except (OSError, UnicodeError):
            pass
    # CLI subcommand phrases from src/literate_ai/cli/<module>.py
    if rel_path.startswith("src/literate_ai/cli/") and rel_path.endswith(".py"):
        stem = posix.stem.replace("_", "-")
        if stem not in {"dispatch", "errors", "__init__", "common"}:
            tokens.add(f"litai {stem}")
            if stem == "docs-impact":
                tokens.add("litai docs")
    return tokens


def _reverse_reference_matches(
    root: Path,
    changed_files: Sequence[str],
    documents: Mapping[str, bytes],
    agent_skill: Path,
) -> list[dict[str, Any]]:
    """Find Markdown docs citing any changed file path, schema ID, or CLI subcommand."""

    token_to_sources: dict[str, set[str]] = defaultdict(set)
    for rel in changed_files:
        if rel.endswith(".md"):
            continue
        for token in _extract_tokens_for_changed_file(root, rel):
            token_to_sources[token].add(rel)
    if not token_to_sources:
        return []

    searchable_docs: dict[str, str] = {}
    if agent_skill.is_file():
        try:
            rel_skill = agent_skill.resolve().relative_to(root).as_posix()
            searchable_docs[rel_skill] = agent_skill.read_text(encoding="utf-8")
        except (OSError, UnicodeError, ValueError):
            pass
    for rel, raw in documents.items():
        try:
            searchable_docs[rel] = raw.decode("utf-8")
        except UnicodeError:
            continue

    matches: list[dict[str, Any]] = []
    for doc_path in sorted(searchable_docs):
        text = searchable_docs[doc_path]
        matched_tokens: list[str] = []
        matched_files: set[str] = set()
        for token, sources in sorted(token_to_sources.items()):
            if token in text:
                matched_tokens.append(token)
                matched_files.update(sources)
        if matched_tokens:
            matches.append(
                {
                    "doc": doc_path,
                    "matched_tokens": matched_tokens,
                    "changed_files": sorted(matched_files),
                    "reason": (
                        "design-traceability reverse reference"
                        if doc_path.endswith("design-traceability.md")
                        else "markdown reverse reference"
                    ),
                }
            )
    return matches


def _extract_cli_top_level_commands(dispatch_path: Path) -> set[str]:
    """Parse ``_TOP_LEVEL_COMMANDS`` frozenset from ``cli/dispatch.py`` safely."""

    if not dispatch_path.is_file():
        return set()
    try:
        tree = ast.parse(dispatch_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, SyntaxError):
        return set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "_TOP_LEVEL_COMMANDS":
                    if (
                        isinstance(node.value, ast.Call)
                        and node.value.args
                        and isinstance(
                            node.value.args[0], (ast.Set, ast.List, ast.Tuple)
                        )
                    ):
                        return {
                            elt.value
                            for elt in node.value.args[0].elts
                            if isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                        }
    return set()


def _detect_unmapped_public_surfaces(
    root: Path,
    changed_files: Sequence[str],
    impact_map: Mapping[str, Any] | None,
) -> list[dict[str, str]]:
    """Flag new/changed CLI commands, v2 schemas, and Flavors without map rules."""

    entries = impact_map.get("entries", ()) if impact_map else ()
    ignored = set(impact_map.get("ignore_public_surfaces", ())) if impact_map else set()

    def _is_mapped(rel_path: str) -> bool:
        return any(
            glob_matches(rel_path, pattern)
            for entry in entries
            for pattern in entry["code_globs"]
        )

    advisories: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for rel in changed_files:
        # 1. v2 JSON schemas
        if rel.startswith("schemas/v2/") and rel.endswith(".schema.json"):
            if rel not in ignored and not _is_mapped(rel):
                key = ("schema-v2", rel)
                if key not in seen:
                    seen.add(key)
                    advisories.append(
                        {
                            "kind": "schema-v2",
                            "surface": PurePosixPath(rel).name,
                            "path": rel,
                            "reason": (
                                "v2 schema is not covered by any documentation "
                                "impact-map rule"
                            ),
                        }
                    )
        # 2. Flavors
        if rel.startswith("flavors/") and rel.endswith("/flavor.md"):
            flavor_name = PurePosixPath(rel).parent.name
            if (
                flavor_name not in ignored
                and rel not in ignored
                and not _is_mapped(rel)
            ):
                key = ("flavor", rel)
                if key not in seen:
                    seen.add(key)
                    advisories.append(
                        {
                            "kind": "flavor",
                            "surface": flavor_name,
                            "path": rel,
                            "reason": (
                                "Flavor is not covered by any documentation "
                                "impact-map rule"
                            ),
                        }
                    )
        # 3. CLI modules & dispatch commands
        if rel.startswith("src/literate_ai/cli/") and rel.endswith(".py"):
            stem = PurePosixPath(rel).stem
            if stem not in {"__init__", "errors", "common", "dispatch"}:
                if rel not in ignored and stem not in ignored and not _is_mapped(rel):
                    key = ("cli-command", rel)
                    if key not in seen:
                        seen.add(key)
                        advisories.append(
                            {
                                "kind": "cli-command",
                                "surface": f"litai {stem.replace('_', '-')}",
                                "path": rel,
                                "reason": (
                                    "CLI command module is not covered by any "
                                    "documentation impact-map rule"
                                ),
                            }
                        )
            if rel == "src/literate_ai/cli/dispatch.py":
                # Check if any top-level command lacks a covering cli-command or
                # subsystem rule only when dispatch itself was modified.
                commands = _extract_cli_top_level_commands(root / rel)
                mapped_ids = {entry["id"] for entry in entries}
                mapped_globs = [
                    pattern for entry in entries for pattern in entry["code_globs"]
                ]
                if not any(glob_matches(rel, pat) for pat in mapped_globs):
                    for cmd in sorted(commands):
                        if cmd in ignored or cmd in mapped_ids:
                            continue
                        key = ("cli-command", f"litai {cmd}")
                        if key not in seen:
                            seen.add(key)
                            advisories.append(
                                {
                                    "kind": "cli-command",
                                    "surface": f"litai {cmd}",
                                    "path": rel,
                                    "reason": (
                                        "CLI dispatch command has no covering "
                                        "documentation impact-map rule"
                                    ),
                                }
                            )
    return advisories


def _expand_doc_patterns(
    patterns: Sequence[str], available_docs: Sequence[str]
) -> list[str]:
    expanded: list[str] = []
    seen: set[str] = set()
    for pattern in patterns:
        if any(ch in pattern for ch in ("*", "?", "[")):
            matched = [doc for doc in available_docs if glob_matches(doc, pattern)]
            for doc in matched:
                if doc not in seen:
                    seen.add(doc)
                    expanded.append(doc)
        else:
            norm = pattern.replace("\\", "/").removeprefix("./")
            if norm not in seen:
                seen.add(norm)
                expanded.append(norm)
    return expanded


def compute_documentation_impact(
    project_path: Path,
    *,
    base_ref: str | None = None,
    changed_files: Sequence[str] = (),
) -> dict[str, Any]:
    """Compute affected docs, matched rules, 1-hop neighbors, and unmapped surfaces."""

    root, project = _resolve_project_context(project_path)
    impact_map, impact_map_source = load_documentation_impact_map(root)
    changed = discover_changed_files(
        root, base_ref=base_ref, explicit_files=changed_files
    )
    agent_skill, documents, assets = _collect_project_docs(root, project)
    framework_directory = (
        project.definition.framework_directory if project is not None else None
    )
    outgoing, incoming, _graph_result, graph_error = _build_link_graph(
        root, agent_skill, documents, assets, framework_directory
    )
    available_docs = sorted(documents)

    # 1. Explicit impact-map rules
    matched_rules: list[dict[str, Any]] = []
    rule_docs: set[str] = set()
    if impact_map is not None:
        for entry in impact_map["entries"]:
            hits = [
                rel
                for rel in changed
                if any(glob_matches(rel, pattern) for pattern in entry["code_globs"])
            ]
            if hits:
                docs = _expand_doc_patterns(entry["docs"], available_docs)
                rule_docs.update(docs)
                matched_rules.append(
                    {
                        "id": entry["id"],
                        "kind": entry["kind"],
                        "matched_files": sorted(hits),
                        "docs": docs,
                        "roadmap_ids": list(entry.get("roadmap_ids", ())),
                        "conference_site_relevant": bool(
                            entry.get("conference_site_relevant", False)
                        ),
                    }
                )

    # 2. Automatic reverse-reference lookup
    reverse_matches = _reverse_reference_matches(root, changed, documents, agent_skill)
    reverse_docs = {item["doc"] for item in reverse_matches}

    # 3. Direct .md edits + 1-hop incoming/outgoing neighbors
    direct_doc_edits = sorted(rel for rel in changed if rel.endswith(".md"))
    link_neighbors: dict[str, dict[str, list[str]]] = {}
    neighbor_docs: set[str] = set()
    for doc in direct_doc_edits:
        inc = sorted(incoming.get(doc, set()))
        out = sorted(outgoing.get(doc, set()))
        link_neighbors[doc] = {"incoming": inc, "outgoing": out}
        neighbor_docs.update(inc)
        neighbor_docs.update(out)

    # 4. Unmapped public-surface additions
    unmapped = _detect_unmapped_public_surfaces(root, changed, impact_map)

    affected_docs = sorted(
        rule_docs | reverse_docs | set(direct_doc_edits) | neighbor_docs
    )
    return {
        "schema": DOCUMENTATION_IMPACT_REPORT_SCHEMA,
        "project_root": str(root),
        "impact_map_source": impact_map_source,
        "base_ref": base_ref,
        "changed_files": list(changed),
        "affected_docs": affected_docs,
        "matched_rules": matched_rules,
        "reverse_reference_matches": reverse_matches,
        "direct_doc_edits": direct_doc_edits,
        "link_neighbors": link_neighbors,
        "unmapped_public_surfaces": unmapped,
        "documentation_graph_error": graph_error,
    }


def _run_optional_mermaid_check(
    root: Path, docs_to_check: Sequence[str] | None = None
) -> dict[str, Any]:
    """Run the cached Mermaid validator for all docs or an explicit impact scope."""

    env = os.environ.copy()
    force_all = env.get("LITAI_DOCS_CHECK_ALL", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if docs_to_check is not None and not docs_to_check and not force_all:
        return {"status": "skipped", "reason": "no impacted Markdown documents"}

    staged_tools = root / "_build" / "tools"
    node_bin = shutil.which("node")
    for tool_dir in (root / "tools" / "documentation", staged_tools / "documentation"):
        validator = tool_dir / "scripts" / "check-mermaid.mjs"
        if node_bin and validator.is_file() and (tool_dir / "node_modules").is_dir():
            break
    else:
        return {
            "status": "skipped",
            "reason": "Node or installed Mermaid documentation tooling unavailable",
        }

    if tool_dir.parent == staged_tools:
        env.setdefault("PUPPETEER_CACHE_DIR", str(staged_tools / "puppeteer"))
    cmd = [node_bin, str(validator), str(root)]
    if docs_to_check is None or force_all:
        cmd.append("--all")
    else:
        cmd.extend(["--changed", *(f"--file={doc}" for doc in docs_to_check)])
    completed = subprocess.run(
        cmd,
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "status": "passed" if completed.returncode == 0 else "failed",
        "exit_code": completed.returncode,
        "stdout": completed.stdout.strip()[:2000],
        "stderr": completed.stderr.strip()[:2000],
    }


def check_project_documentation(
    project_path: Path,
    *,
    changed_only: bool = False,
    base_ref: str | None = None,
    changed_files: Sequence[str] = (),
    run_mermaid: bool = True,
) -> dict[str, Any]:
    """Run scoped (--changed) or full (--all) documentation graph & link validation."""

    root, project = _resolve_project_context(project_path)
    agent_skill, documents, assets = _collect_project_docs(root, project)
    framework_directory = (
        project.definition.framework_directory if project is not None else None
    )

    impact: dict[str, Any] | None = None
    if changed_only:
        impact = compute_documentation_impact(
            root, base_ref=base_ref, changed_files=changed_files
        )

    errors: list[dict[str, str]] = []
    graph_summary: dict[str, Any] = {
        "entrypoint": None,
        "reachable_documents": 0,
        "link_count": 0,
        "asset_count": len(assets),
    }
    try:
        graph = validate_documentation_graph(
            project_root=root,
            agent_skill=agent_skill,
            documents=documents,
            assets=assets,
            framework_directory=framework_directory,
        )
        graph_summary = {
            "entrypoint": graph["entrypoint"],
            "reachable_documents": len(graph["reachable_documents"]),  # type: ignore[arg-type]
            "link_count": len(graph["links"]),  # type: ignore[arg-type]
            "asset_count": len(graph["assets"]),  # type: ignore[arg-type]
        }
    except DocumentationError as exc:
        errors.append({"code": exc.code, "message": exc.message})

    if changed_only and impact is not None:
        entrypoint = graph_summary["entrypoint"]
        checked_docs = [
            doc
            for doc in impact["affected_docs"]
            if doc in documents
            or (doc == entrypoint and Path(doc).suffix.lower() in {".md", ".markdown"})
        ]
    else:
        checked_docs = sorted(documents)

    mermaid: dict[str, Any] = {"status": "skipped", "reason": "disabled"}
    if run_mermaid and not errors:
        mermaid = _run_optional_mermaid_check(
            root,
            docs_to_check=checked_docs if changed_only else None,
        )
        if mermaid["status"] == "failed":
            errors.append(
                {
                    "code": "docs.mermaid_invalid",
                    "message": mermaid.get("stderr") or "Mermaid validation failed",
                }
            )

    return {
        "schema": DOCUMENTATION_CHECK_REPORT_SCHEMA,
        "ok": not errors,
        "mode": "changed" if changed_only else "all",
        "project_root": str(root),
        "checked_documents": checked_docs,
        "graph": graph_summary,
        "mermaid": mermaid,
        "errors": errors,
        "impact": impact,
    }


__all__ = [
    "DEFAULT_IMPACT_MAP_RELATIVE_PATH",
    "DOCUMENTATION_CHECK_REPORT_SCHEMA",
    "DOCUMENTATION_IMPACT_MAP_SCHEMA",
    "DOCUMENTATION_IMPACT_REPORT_SCHEMA",
    "DocumentationImpactError",
    "check_project_documentation",
    "compute_documentation_impact",
    "discover_changed_files",
    "glob_matches",
    "load_documentation_impact_map",
    "validate_impact_map",
]
