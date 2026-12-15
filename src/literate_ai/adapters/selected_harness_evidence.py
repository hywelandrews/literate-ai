"""Genuine disposable direct/wrapper runs, pending transactional evidence renewal."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes

from .harness_complete_tree import complete_scope
from .harness_inventory import (
    HARNESS_COMMAND_TIMEOUT_SECONDS,
    HARNESS_DIAGNOSTIC_CHARS,
    HARNESS_WRAPPER_FILENAME,
    execute_harness_wrapper_parity,
    execute_strict_harness_baseline,
    render_harness_wrapper,
    validate_harness_command_timeout,
    validate_harness_diagnostic_limit,
)
from .harness_tree import copy_retained_source_tree
from .retained_layout_recovery import _PAYLOAD_LIMITS, _read_file
from .retained_project_inputs import _directory_access
from .selected_harness_source import SelectedHarnessSource


@dataclass(frozen=True, slots=True)
class SelectedHarnessEvidence:
    """Passive run results; neither published metadata nor a receipt or live grant."""

    canonical_bytes: bytes

    def to_dict(self):
        return json.loads(self.canonical_bytes)

    @property
    def identity(self):
        return canonical_identity(self.to_dict()).uri


def capture_selected_harness_evidence(
    source,
    *,
    expected_source_identity,
    acknowledge,
    timeout_seconds=HARNESS_COMMAND_TIMEOUT_SECONDS,
    diagnostic_limit_chars=HARNESS_DIAGNOSTIC_CHARS,
):
    """Run exactly the currently recorded inventory from complete disposable copies.

    The expected observation binds current native source and metadata hashes,
    including the stored commands and wrapper. A stale scope needs explicit
    refresh; this owner never invents commands, repairs metadata or publishes
    qualification. The ordinary strict runner requires real nonempty all-passing
    test counts and unchanged inputs throughout the direct run.
    """
    if acknowledge is not True:
        raise ValueError("Selected harness execution requires acknowledgement")
    if type(source) is not SelectedHarnessSource:
        raise TypeError("Typed current selected harness source required")
    if expected_source_identity != source.identity:
        raise ValueError("Selected harness execution acknowledgement differs")
    timeout_seconds = validate_harness_command_timeout(timeout_seconds)
    diagnostic_limit_chars = validate_harness_diagnostic_limit(diagnostic_limit_chars)
    source.require_current()
    with _directory_access(source.project_root) as access:
        if access is None:
            raise ValueError("Selected harness execution requires native access")
        inventory_raw, _ = _read_file(
            access.directory((".literate",))[0],
            "harness-inventory.json",
            _PAYLOAD_LIMITS.max_file_bytes,
        )
        wrapper_raw, _ = _read_file(
            access.directory(())[0],
            HARNESS_WRAPPER_FILENAME,
            _PAYLOAD_LIMITS.max_file_bytes,
        )
    inventory = json.loads(inventory_raw)
    scope = complete_scope(source.tree)
    if inventory.get("source_scope") != scope:
        raise ValueError(
            "Selected harness scope is stale; explicit evidence refresh required"
        )
    if not any(
        wrapper_raw
        == render_harness_wrapper(
            inventory,
            legacy_directory=source.layout.implementation_directory,
            _include_documentation_targets=include_documentation_targets,
        ).encode("utf-8")
        for include_documentation_targets in (True, False)
    ):
        raise ValueError("Selected harness wrapper differs from its recorded inventory")
    source.require_current()
    with tempfile.TemporaryDirectory(
        prefix=".literate-ai-selected-direct-", dir=source.project_root.parent
    ) as workspace:
        execution = Path(workspace) / "source"
        copy_retained_source_tree(
            source.implementation_root, execution, scope, source_context=source
        )
        direct = execute_strict_harness_baseline(
            inventory,
            legacy_root=execution,
            timeout_seconds=timeout_seconds,
            diagnostic_limit_chars=diagnostic_limit_chars,
        )
    source.require_current()
    parity = execute_harness_wrapper_parity(
        inventory,
        direct,
        project_root=source.project_root,
        legacy_root=source.implementation_root,
        timeout_seconds=timeout_seconds,
        diagnostic_limit_chars=diagnostic_limit_chars,
        source_context=source,
    )
    if direct.get("state") != "passed" or parity.get("state") != "passed":
        raise ValueError("Selected harness evidence did not pass every required phase")
    source.require_current()
    return SelectedHarnessEvidence(
        canonical_json_bytes(
            {
                "schema": "literate-ai/selected-harness-evidence@1",
                "state": "captured-awaiting-metadata-renewal",
                "source_observation_identity": source.identity,
                "source_content_identity": source.tree.identity,
                "inventory_identity": canonical_identity(inventory).uri,
                "layout_identity": source.layout.layout_identity,
                "direct_run": direct,
                "wrapper_parity": parity,
                "qualified": False,
                "mutation_authorized": False,
            }
        )
    )
