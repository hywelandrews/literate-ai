"""Display-only ours/base/theirs evidence for ``litai update`` conflicts.

Classification already names conflicts. Operators and coding agents still need the
three blobs. This module never writes markers into the project tree.
"""

from __future__ import annotations

import difflib
import inspect
from pathlib import Path
from typing import Any

from literate_ai.adapters.project_updates import (
    _identity,
    _local_bytes,
    _upstream_template,
)
from literate_ai.adapters.repository_updates import (
    PlannedRepositoryLineageUpdate,
    _prospective_content,
)
from literate_ai.adapters.update_merge import merge_text_with_markers
from literate_ai.contracts import (
    ProjectUpdateClassification,
    ProjectUpdatePlan,
)

CONFLICT_DIFF_SCHEMA = "literate-ai/project-update-conflict-diff@1"
_BINARY_PLACEHOLDER = "(binary content omitted)\n"


def _decode_side(content: bytes | None) -> str | None:
    if content is None:
        return None
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return _BINARY_PLACEHOLDER
    if "\0" in text:
        return _BINARY_PLACEHOLDER
    return text


def _identity_dict(content: bytes | None) -> dict[str, str] | None:
    if content is None:
        return None
    identity = _identity(content)
    return identity.to_dict()


def _two_way_hunk_markers(ours: str, theirs: str) -> str:
    """Emit minimal hunk-level two-way conflict markers when base is unavailable."""
    ours_lines = ours.splitlines()
    theirs_lines = theirs.splitlines()
    matcher = difflib.SequenceMatcher(None, ours_lines, theirs_lines, autojunk=False)
    lines: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            lines.extend(ours_lines[i1:i2])
        else:
            lines.append("<<<<<<< ours")
            lines.extend(ours_lines[i1:i2])
            lines.append("=======")
            lines.extend(theirs_lines[j1:j2])
            lines.append(">>>>>>> theirs")
    return "\n".join(lines) + ("\n" if lines else "")


def _conflict_markers(
    path: str,
    *,
    ours: str | None,
    base: str | None,
    theirs: str | None,
) -> str:
    """Render a display-only diff3 conflict. Nothing is written to disk."""

    header = f"--- {path}\n+++ {path}\n"
    if ours is None and theirs is None and base is None:
        return header + "(no recoverable sides)\n"
    is_text = (
        ours is not None
        and theirs is not None
        and ours != _BINARY_PLACEHOLDER
        and theirs != _BINARY_PLACEHOLDER
        and base != _BINARY_PLACEHOLDER
    )
    if is_text and base is not None:
        merged = merge_text_with_markers(
            base.encode("utf-8"),
            ours.encode("utf-8"),
            theirs.encode("utf-8"),
        )
        if merged is not None:
            if merged and not merged.endswith("\n"):
                merged += "\n"
            return header + merged
    if is_text and base is None:
        return header + _two_way_hunk_markers(ours, theirs)

    lines = [f"--- {path}", f"+++ {path}"]
    lines.append("<<<<<<< ours")
    if ours is not None:
        lines.extend(ours.splitlines())
    if base is not None:
        lines.append("||||||| base")
        lines.extend(base.splitlines())
    lines.append("=======")
    if theirs is not None:
        lines.extend(theirs.splitlines())
    lines.append(">>>>>>> theirs")
    return "\n".join(lines) + "\n"


def conflict_diff_document(
    path: str,
    *,
    ours: bytes | None,
    base: bytes | None,
    theirs: bytes | None,
) -> dict[str, Any]:
    ours_text = _decode_side(ours)
    base_text = _decode_side(base)
    theirs_text = _decode_side(theirs)
    unified = _conflict_markers(
        path, ours=ours_text, base=base_text, theirs=theirs_text
    )
    return {
        "schema": CONFLICT_DIFF_SCHEMA,
        "path": path,
        "ours": ours_text,
        "base": base_text,
        "theirs": theirs_text,
        "ours_identity": _identity_dict(ours),
        "base_identity": _identity_dict(base),
        "theirs_identity": _identity_dict(theirs),
        "unified_diff": unified,
    }


def framework_conflict_diffs(
    root: Path, plan: ProjectUpdatePlan
) -> list[dict[str, Any]]:
    """Attach local and template bytes to each framework-template conflict."""

    baseline_paths = {
        item.path for item in plan.files if item.baseline_identity is not None
    }
    profile = "generated"
    contained_generated = False
    try:
        from literate_ai.adapters.project_initialization import (
            INITIALIZATION_BASELINE_FILE,
        )
        from literate_ai.adapters.project_updates import _read_contract
        from literate_ai.contracts import ProjectInitializationBaseline
        from literate_ai.projects import ProjectConfigurationStore

        context = ProjectConfigurationStore.context(root)
        if context.framework_root != root:
            baseline = _read_contract(
                context.root,
                INITIALIZATION_BASELINE_FILE,
                ProjectInitializationBaseline,
            )
            profile = baseline.profile
            if profile != "native":
                snapshot = ProjectConfigurationStore(context.root).read()
                contained_generated = (
                    snapshot.definition.framework_directory == "litai"
                    and snapshot.definition.agent_skill.startswith("litai/")
                )
    except Exception:
        profile = "generated"
        contained_generated = False
    upstream = (
        _upstream_template(baseline_paths, profile="native")
        if profile == "native"
        and "profile" in inspect.signature(_upstream_template).parameters
        else (
            _upstream_template(baseline_paths, contained=True, root=root)
            if contained_generated
            and "contained" in inspect.signature(_upstream_template).parameters
            else _upstream_template(baseline_paths)
        )
    )
    diffs: list[dict[str, Any]] = []
    for item in plan.files:
        if item.classification is not ProjectUpdateClassification.CONFLICT:
            continue
        diffs.append(
            dict(
                conflict_diff_document(
                    item.path,
                    ours=_local_bytes(root, item.path),
                    base=None
                    if item.base_text is None
                    else item.base_text.encode("utf-8"),
                    theirs=upstream.get(item.path),
                ),
                file_identity=item.identity.to_dict(),
                base_status="verified" if item.base_text is not None else "unavailable",
            )
        )
    return diffs


def lineage_conflict_diffs(
    root: Path, planned: PlannedRepositoryLineageUpdate
) -> list[dict[str, Any]]:
    """Attach local and prospective catalog bytes to each inherited conflict."""

    upstream = _prospective_content(planned.catalogs)
    diffs: list[dict[str, Any]] = []
    for item in planned.contract.files:
        if item.classification is not ProjectUpdateClassification.CONFLICT:
            continue
        inherited = upstream.get(item.path)
        diffs.append(
            dict(
                conflict_diff_document(
                    item.path,
                    ours=_local_bytes(root, item.path),
                    base=None
                    if item.base_text is None
                    else item.base_text.encode("utf-8"),
                    theirs=None if inherited is None else inherited.content,
                ),
                file_identity=item.identity.to_dict(),
                base_status="verified" if item.base_text is not None else "unavailable",
            )
        )
    return diffs


def enrich_conflict_files(
    files: list[dict[str, Any]], diffs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Copy display-only sides onto conflict file records in the JSON envelope."""

    by_path = {item["path"]: item for item in diffs}
    enriched: list[dict[str, Any]] = []
    for item in files:
        extra = by_path.get(item.get("path"))
        if item.get("classification") != "conflict" or extra is None:
            enriched.append(item)
            continue
        enriched.append(
            {
                **item,
                "ours": extra["ours"],
                "base": extra["base"],
                "theirs": extra["theirs"],
                "unified_diff": extra["unified_diff"],
            }
        )
    return enriched


__all__ = [
    "CONFLICT_DIFF_SCHEMA",
    "conflict_diff_document",
    "enrich_conflict_files",
    "framework_conflict_diffs",
    "lineage_conflict_diffs",
]
