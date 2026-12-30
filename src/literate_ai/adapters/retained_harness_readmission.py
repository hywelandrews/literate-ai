"""Reviewed replacement of an unqualified retained harness after adoption."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
from argparse import Namespace
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from literate_ai._filesystem import stat_is_link_or_reparse
from literate_ai.adapters.component_markdown import parse_component_markdown
from literate_ai.adapters.conversion_authority import (
    CONVERSION_AUTHORITY_FILE,
    FilesystemConversionAuthorityStore,
)
from literate_ai.adapters.flavor_markdown import parse_flavor_markdown
from literate_ai.adapters.harness_inventory import (
    HARNESS_BASELINE_SCHEMA,
    HARNESS_DIAGNOSTIC_CHARS,
    HARNESS_PARITY_SCHEMA,
    HARNESS_WRAPPER_FILENAME,
    classify_ci,
    execute_harness_baseline,
    execute_harness_wrapper_parity,
    inspect_harness,
    legacy_shim_authority,
    render_harness_wrapper,
    validate_harness_command_timeout,
)
from literate_ai.adapters.harness_tree import (
    capture_retained_source_scope,
    copy_retained_source_tree,
    observe_retained_tree,
)
from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock
from literate_ai.adapters.project_initialization import (
    KNOWN_FLAVOR_SELECTORS,
    record_project_authority_review,
)
from literate_ai.adapters.project_validation import (
    FilesystemProjectValidationAdapter,
    ProjectValidationError,
    validated_project_authority_identity,
)
from literate_ai.adapters.retained_command_renewal import (
    COMMAND_SELECTION_SCHEMA,
    EXECUTABLE_RENEWABLE_PHASES,
    PLAN_SCHEMA_V2,
    RetainedCommandRenewalError,
    apply_command_renewal_to_inventory,
    build_cli_command_renewal_selection,
    capture_source_members,
    capture_supporting_files,
    describe_detected_commands,
    describe_prior_test_receipt,
    load_command_renewal_selection_file,
    load_retained_harness_readmission_record,
    validate_renewal_commands,
    validate_renewal_owner,
    validate_retained_harness_readmission_plan,
)
from literate_ai.adapters.retained_harness_receipts import (
    retained_harness_receipt_policy,
    retained_harness_runner_identity,
)
from literate_ai.adapters.retained_harness_remote import (
    RetainedHarnessRemoteError,
    RetainedHarnessSshExecutor,
    retained_harness_runtime_requirements,
)
from literate_ai.adapters.retained_layout import (
    LEGACY_WRAPPER_SHIM_SELECTOR,
    RETAINED_LAYOUT_PATH,
    ResolvedRetainedLayout,
    RetainedLayoutDeclaration,
    RetainedLayoutError,
    resolve_structural_layout,
)
from literate_ai.application.project_authority import AUTHORITY_REVIEW_MARKER
from literate_ai.contracts import (
    ContentIdentity,
    ExecutionWorker,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.projects import (
    PinnedInputClosure,
    ProjectConfigurationStore,
    load_project,
)

PLAN_SCHEMA = "literate-ai/retained-harness-readmission-plan@1"
HISTORY = ".literate/retained-harness-readmission"
INVENTORY = ".literate/harness-inventory.json"
BASELINE = ".literate/legacy-harness-baseline.json"
PARITY = ".literate/legacy-wrapper-parity.json"
LIFT_SHIFT = ".literate/legacy-lift-shift.json"
_PARITY_SOURCE_CAPTURE_ATTEMPTS = 2
_PHASE_LIST = (
    r"(?:none|`(?:build|test|package|ci)`(?:, `(?:build|test|package|ci)`){0,3})"
)
_BASELINE_SUMMARY = re.compile(
    r"^This Component exposes the quarantined project's proven pipeline "
    r"through the\r?\n"
    r"(?:top-level )?`(?:litai/)?litai\.harness\.mk` boundary\. "
    r"Proven stages \(direct baseline ran\) are\r?\n"
    + _PHASE_LIST
    + r"; recorded but not executed are "
    + _PHASE_LIST
    + r"; missing stages are\r?\n"
    + _PHASE_LIST
    + r" and fail loudly rather than becoming silent no-ops\.(?=\r?$)",
    re.MULTILINE,
)


class RetainedHarnessReadmissionError(RuntimeError):
    """A retained harness cannot be safely replaced."""

    def __init__(self, code: str, message: str) -> None:
        self.code = f"retained_harness.{code}"
        self.message = message
        super().__init__(f"{self.code}: {message}")


def _fail(code: str, message: str) -> None:
    raise RetainedHarnessReadmissionError(code, message)


def _identity(value: object) -> str:
    if isinstance(value, bytes):
        return f"sha256:{__import__('hashlib').sha256(value).hexdigest()}"
    return canonical_identity(value).uri


def _baseline_summaries(content: str) -> list[re.Match[str]]:
    """Recognize prose facts without editing a quoted Markdown example."""
    excluded: list[tuple[int, int]] = []
    fence: str | None = None
    start = offset = 0
    for line in content.splitlines(keepends=True):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\r\n"))
        if marker:
            token, rest = marker.groups()
            if fence is None:
                fence, start = token, offset
            elif token[0] == fence[0] and len(token) >= len(fence) and not rest.strip():
                excluded.append((start, offset + len(line)))
                fence = None
        offset += len(line)
    if fence is not None:
        excluded.append((start, len(content)))
    return [
        match
        for match in _BASELINE_SUMMARY.finditer(content)
        if not any(start <= match.start() < end for start, end in excluded)
    ]


def _readmitted_shim_authority(
    root: Path,
    inventory: dict[str, Any],
    baseline: dict[str, Any],
    *,
    wrapper_component: str = "components/legacy-project-wrapper",
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Keep authored authority; update only the recognized generated facts."""
    generated = legacy_shim_authority(
        inventory, baseline, wrapper_component=wrapper_component
    )
    component = f"{wrapper_component}/component.md"
    preserved: dict[str, str] = {}
    for relative in generated:
        try:
            preserved[relative] = (
                _safe_path(root, relative).read_bytes().decode("utf-8")
            )
        except UnicodeError:
            _fail(
                "shim_authority_invalid", "Existing shim authority must be valid UTF-8"
            )
    before = dict(preserved)
    old_matches = _baseline_summaries(before[component])
    new_matches = _baseline_summaries(generated[component])
    if len(old_matches) != 1 or len(new_matches) != 1:
        _fail(
            "shim_ownership_ambiguous",
            "Readmission requires one recognized baseline summary; "
            "authored authority was preserved",
        )
    old = old_matches[0]
    old_summary = old.group()
    new_summary = new_matches[0].group()
    if "\r\n" in old_summary:
        new_summary = new_summary.replace("\n", "\r\n")
    preserved[component] = (
        before[component][: old.start()] + new_summary + before[component][old.end() :]
    )
    changes = []
    for relative, content in preserved.items():
        changed = content != before[relative]
        changes.append(
            {
                "path": relative,
                "before_identity": _identity(before[relative].encode("utf-8")),
                "after_identity": _identity(content.encode("utf-8")),
                "change": "baseline-summary" if changed else "preserved",
                # Only fixed framework text and closed phase labels enter the plan.
                "before_summary": old_summary if changed else None,
                "after_summary": new_summary if changed else None,
            }
        )
    return preserved, changes


def _safe_path(root: Path, relative: str, *, must_exist: bool = True) -> Path:
    raw = PurePosixPath(relative)
    if (
        raw.is_absolute()
        or raw.as_posix() != relative
        or any(part in {"", ".", ".."} for part in raw.parts)
    ):
        _fail("unsafe_path", f"metadata path is unsafe: {relative}")
    if (
        not relative.startswith("litai/")
        and (
            relative
            in {
                "litai.harness.mk",
                "literate.project.json",
                "literate.release.json",
                "SKILL.md",
            }
            or relative.startswith(
                (
                    ".literate/",
                    "components/",
                    "docs/",
                    "flavors/",
                    "routing/",
                    "samples/",
                    "skills/",
                    "workflows/",
                )
            )
        )
        and (root / "litai" / "literate.project.json").is_file()
        and not (root / "litai" / "literate.project.json").is_symlink()
    ):
        raw = PurePosixPath("litai") / raw
    path = root
    for part in raw.parts:
        path = path / part
        if path.is_symlink():
            _fail("unsafe_path", f"metadata path must not traverse a link: {relative}")
    if must_exist and not path.is_file():
        _fail("metadata_missing", f"required metadata is unavailable: {relative}")
    return path


def _preserved_authority_inputs(
    root: Path,
    *,
    wrapper_component: str = "components/legacy-project-wrapper",
) -> PinnedInputClosure:
    """Fence referenced authored files while the generated summary is replaced."""
    project = _load_readmission_project(root)
    closure = PinnedInputClosure.for_project(project)
    component = _safe_path(root, f"{wrapper_component}/component.md")
    authored = parse_component_markdown(
        component, component.read_bytes().decode("utf-8"), project_root=root
    )

    def pin(path: Path, expected_identity: ContentIdentity | None = None) -> None:
        # The Component itself is fenced by old_documents and intentionally may
        # acquire new baseline facts. All other referenced bytes must survive.
        if path == component:
            return
        closure.pin(
            path,
            boundary=root,
            label="readmission:" + path.relative_to(root).as_posix(),
            expected_identity=expected_identity,
        )

    for uri in authored.specification_roots:
        pin(component.parent / uri)
    global_kinds = {
        "model-selection",
        "routing-policy",
        "specification-to-source-skill",
        "toolchain-constraint",
        "workflow",
    }
    selectors = (
        authored.workflow_definition,
        authored.routing_policy,
        *authored.authoring_inputs,
        *authored.acceptance_contracts,
        *(item.interface for item in authored.provides if item.interface is not None),
        *(
            item.integration_contract
            for item in authored.source_dependencies
            if item.integration_contract is not None
        ),
    )
    for selector in selectors:
        target = (
            _safe_path(root, selector.uri, must_exist=False)
            if selector.kind in global_kinds
            else component.parent / selector.uri
        )
        pin(target, selector.pin)
    flavor_path = _safe_path(root, "flavors/legacy-project-shim/flavor.md")
    flavor = parse_flavor_markdown(flavor_path.read_bytes(), source=str(flavor_path))
    for uri in (
        *flavor.specification_roots,
        *(item.uri for item in flavor.authoring_inputs),
        *(item.content.uri for item in flavor.contributions),
    ):
        pin(flavor_path.parent / uri)
    closure.require_unchanged()
    return closure


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail("metadata_invalid", f"{path.name} is not valid JSON")
        raise AssertionError from exc
    if not isinstance(value, dict):
        _fail("metadata_invalid", f"{path.name} must contain one object")
    return value


def _load_readmission_project(root: Path):
    try:
        return load_project(root)
    except RetainedLayoutError:
        _fail("lift_shift_invalid", "retained layout is invalid or unavailable")


@contextmanager
def _readmission_lifecycle_lock(root: Path):
    try:
        lock = project_lifecycle_lock(root, operation="retained-harness.readmit")
        entered = lock.__enter__()
    except RetainedLayoutError:
        _fail("lift_shift_invalid", "retained layout is invalid or unavailable")
    try:
        yield entered
    except BaseException as exc:
        if not lock.__exit__(type(exc), exc, exc.__traceback__):
            raise
    else:
        lock.__exit__(None, None, None)


def _layout(root: Path) -> ResolvedRetainedLayout:
    lift_shift = _load_json(_safe_path(root, LIFT_SHIFT))
    if lift_shift.get("state") not in {"passed", "relocated-unqualified"}:
        _fail("lift_shift_unqualified", "retained lift-and-shift has not passed")
    try:
        return resolve_structural_layout(root, lift_shift)
    except RetainedLayoutError:
        _fail(
            "lift_shift_invalid", "retained implementation path is unsafe or redirected"
        )


def _conversion(root: Path, project_id: str) -> dict[str, Any]:
    state = FilesystemConversionAuthorityStore(root).load_optional()
    if state is None:
        _fail("not_adopted", "project has no conversion authority")
    if state.project_id != project_id:
        _fail("project_mismatch", "conversion authority identifies another project")
    if state.release_authority != "original-source":
        _fail(
            "source_not_authoritative",
            "readmission is available only while original source remains authoritative",
        )
    return state.to_dict()


def _readmitted_selectors(selectors: tuple[str, ...]) -> tuple[str, ...]:
    retained = tuple(
        selector
        for selector in selectors
        if KNOWN_FLAVOR_SELECTORS.get(selector.removeprefix("+")) != "build.system"
        and selector != LEGACY_WRAPPER_SHIM_SELECTOR
    )
    return (*retained, LEGACY_WRAPPER_SHIM_SELECTOR)


def _retain_admitted_stages(
    old_inventory: dict[str, Any],
    new_inventory: dict[str, Any],
    stage_ids: tuple[str, ...],
    *,
    implementation: Path,
) -> dict[str, Any]:
    """Carry exact reviewed stages that fresh inspection cannot rediscover."""

    if any(not isinstance(stage_id, str) or not stage_id for stage_id in stage_ids):
        _fail("stage_selection_invalid", "retained stage IDs must be non-empty strings")
    if len(set(stage_ids)) != len(stage_ids):
        _fail("stage_selection_invalid", "retained stage IDs must be unique")
    if not stage_ids:
        return new_inventory

    raw_old_stages = old_inventory.get("stages")
    if not isinstance(raw_old_stages, list):
        _fail("inventory_invalid", "current harness inventory has no stage list")
    old_stages = {
        stage.get("id"): stage
        for stage in raw_old_stages
        if isinstance(stage, dict) and isinstance(stage.get("id"), str)
    }
    selected: dict[str, dict[str, Any]] = {}
    for stage_id in stage_ids:
        stage = old_stages.get(stage_id)
        if stage is None:
            _fail(
                "stage_not_admitted",
                f"retained stage is not present in the current inventory: {stage_id}",
            )
        if stage_id.split(".", 1)[0] not in {"build", "test", "package", "ci"}:
            _fail(
                "stage_selection_invalid",
                f"retained stage is not an executable harness phase: {stage_id}",
            )
        command = stage.get("command")
        evidence = stage.get("evidence")
        cwd = stage.get("cwd", ".")
        if not all(isinstance(value, str) and value for value in (command, evidence)):
            _fail("inventory_invalid", f"retained stage is incomplete: {stage_id}")
        if not isinstance(cwd, str) or not cwd:
            _fail("inventory_invalid", f"retained stage cwd is invalid: {stage_id}")
        _safe_path(implementation, evidence)
        selected[stage_id] = dict(stage)

    raw_new_stages = new_inventory.get("stages")
    if not isinstance(raw_new_stages, list):
        _fail("inventory_invalid", "re-inspected harness inventory has no stage list")
    merged: list[dict[str, Any]] = []
    present: set[str] = set()
    for raw_stage in raw_new_stages:
        if not isinstance(raw_stage, dict) or not isinstance(raw_stage.get("id"), str):
            _fail("inventory_invalid", "re-inspected harness contains an invalid stage")
        stage_id = raw_stage["id"]
        merged.append(dict(selected.get(stage_id, raw_stage)))
        present.add(stage_id)
    for raw_stage in raw_old_stages:
        if not isinstance(raw_stage, dict):
            continue
        stage_id = raw_stage.get("id")
        if stage_id in selected and stage_id not in present:
            merged.append(dict(selected[stage_id]))
            present.add(stage_id)

    commands = {
        stage["id"]: {
            key: value
            for key, value in stage.items()
            if key in {"command", "cost", "cwd", "evidence", "id"}
        }
        for stage in merged
        if "." not in stage["id"]
    }
    findings = list(new_inventory.get("findings", []))
    findings.extend(
        {
            "detector_id": "operator.retained-stage",
            "path": selected[stage_id]["evidence"],
            "detail": (
                "previously admitted stage retained by explicit review: " + stage_id
            ),
        }
        for stage_id in stage_ids
    )
    result = {
        **new_inventory,
        "stages": merged,
        "commands": commands,
        "findings": findings,
    }
    result["source_scope"] = capture_retained_source_scope(
        implementation,
        required_paths=tuple(stage["evidence"] for stage in merged),
    )
    return result


def _translate_renewal_error(exc: RetainedCommandRenewalError) -> None:
    raise RetainedHarnessReadmissionError(
        exc.code.removeprefix("retained_harness."),
        exc.message,
    ) from exc


def plan_retained_harness_readmission(
    selected: Path,
    *,
    execution_worker: ExecutionWorker | None = None,
    worker_catalog_identity: ContentIdentity | None = None,
    timeout_seconds: int = 1800,
    retained_stage_ids: tuple[str, ...] = (),
    command_selection_path: Path | None = None,
    renew_commands: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Re-inspect one wrapped implementation without changing project bytes."""

    timeout_seconds = validate_harness_command_timeout(timeout_seconds)
    if (execution_worker is None) != (worker_catalog_identity is None):
        _fail(
            "worker_binding_invalid",
            "remote worker and catalog identity must be selected together",
        )
    if command_selection_path is not None and renew_commands:
        _fail(
            "selection_conflict",
            "specify either --command-selection or --renew-command, not both",
        )
    has_renewal = command_selection_path is not None or bool(renew_commands)
    project = _load_readmission_project(selected)
    root = project.root
    conversion = _conversion(root, project.definition.project_id)
    layout = _layout(root)
    implementation_relative = layout.implementation_directory
    implementation = layout.implementation_root
    inventory_path = _safe_path(root, INVENTORY)
    baseline_path = _safe_path(root, BASELINE)
    parity_path = _safe_path(root, PARITY)
    wrapper_path = _safe_path(root, HARNESS_WRAPPER_FILENAME)
    manifest_path = _safe_path(root, "literate.project.json")
    authority_path = _safe_path(root, CONVERSION_AUTHORITY_FILE)
    old_inventory = _load_json(inventory_path)
    excluded_files = layout.effective_excluded_files(project)
    detected_inventory = inspect_harness(implementation, excluded_files=excluded_files)

    owner_binding: dict[str, Any] | None = None
    command_renewal_section: dict[str, Any] | None = None
    source_members: list[dict[str, Any]] | None = None

    if has_renewal:
        try:
            if command_selection_path is not None:
                selection, selection_file_identity = (
                    load_command_renewal_selection_file(command_selection_path)
                )
                selection_source = "file"
            else:
                selection = build_cli_command_renewal_selection(
                    renew_commands,
                    owner=layout.wrapper_component,
                    implementation=implementation,
                    old_inventory=old_inventory,
                )
                selection_file_identity = None
                selection_source = "cli"
            owner_binding = validate_renewal_owner(root, layout, selection["owner"])
            selection_identity = _identity(selection)
            captured_paths = set(detected_inventory["source_scope"]["paths"])
            _validated_cmds, make_supporting, working_directories = (
                validate_renewal_commands(
                    selection,
                    implementation=implementation,
                    captured_paths=captured_paths,
                )
            )
            (
                new_inventory,
                old_commands_map,
                proposed_commands_map,
                replaced_phases,
                retained_phases,
                extra_supporting,
            ) = apply_command_renewal_to_inventory(
                old_inventory,
                detected_inventory,
                selection=selection,
                selection_identity=selection_identity,
                retained_stage_ids=retained_stage_ids,
                implementation=implementation,
            )
            supporting_files = capture_supporting_files(
                implementation, [*make_supporting, *extra_supporting]
            )
            source_members = capture_source_members(
                implementation, new_inventory["source_scope"]["paths"]
            )
            detected_commands, detected_findings = describe_detected_commands(
                detected_inventory
            )
        except RetainedCommandRenewalError as exc:
            _translate_renewal_error(exc)
    else:
        new_inventory = _retain_admitted_stages(
            old_inventory,
            detected_inventory,
            retained_stage_ids,
            implementation=implementation,
        )
        if "workspace_links" in old_inventory:
            new_inventory["workspace_links"] = old_inventory["workspace_links"]
    if execution_worker is not None and new_inventory.get("workspace_links"):
        _fail(
            "remote_workspace_links_unsupported",
            "remote readmission does not yet transport external workspace links",
        )
    bridge_file = root / ".literate/retained-python-bridge.json"
    if execution_worker is not None and (
        bridge_file.exists() or bridge_file.is_symlink()
    ):
        _fail(
            "remote_python_bridge_unsupported",
            "remote readmission does not transport retained Python library bridges",
        )
    source_tree = observe_retained_tree(
        implementation,
        new_inventory["source_scope"],
        excluded_files=excluded_files,
    )["source_tree"]
    wrapper = render_harness_wrapper(
        new_inventory, legacy_directory=implementation_relative
    ).encode("utf-8")
    expected_policy = retained_harness_receipt_policy(new_inventory)
    selectors = project.definition.default_flavor_selectors
    if LEGACY_WRAPPER_SHIM_SELECTOR not in project.flavor_selectors_for(
        layout.wrapper_root
    ):
        selectors = _readmitted_selectors(selectors)
    expected_phases = [
        {"phase": stage["id"]}
        for stage in new_inventory["stages"]
        if stage["id"].split(".", 1)[0] in {"build", "test", "package", "ci"}
    ]
    shim, shim_changes = _readmitted_shim_authority(
        root,
        new_inventory,
        {
            "schema": HARNESS_BASELINE_SCHEMA,
            "state": "passed",
            "phases": expected_phases,
        },
        wrapper_component=layout.wrapper_component,
    )
    preserved_inputs = _preserved_authority_inputs(
        root, wrapper_component=layout.wrapper_component
    )
    review = FilesystemProjectValidationAdapter().documentation_review(
        root, include_test_receipt=False
    )
    preserved_inputs.require_unchanged()
    document = review.get("document")
    if review.get("state") not in {"current", "stale"} or not isinstance(document, str):
        _fail("authority_review_invalid", "project documentation authority is invalid")
    review_path = _safe_path(root, document)
    baseline_bytes = baseline_path.read_bytes()
    parity_bytes = parity_path.read_bytes()
    wrapper_bytes = wrapper_path.read_bytes()
    old_documents = {
        INVENTORY: _identity(inventory_path.read_bytes()),
        BASELINE: _identity(baseline_bytes),
        PARITY: _identity(parity_bytes),
        HARNESS_WRAPPER_FILENAME: _identity(wrapper_bytes),
        "literate.project.json": _identity(manifest_path.read_bytes()),
        CONVERSION_AUTHORITY_FILE: _identity(authority_path.read_bytes()),
        LIFT_SHIFT: _identity(_safe_path(root, LIFT_SHIFT).read_bytes()),
        document: _identity(review_path.read_bytes()),
    }
    if has_renewal:
        layout_file = root / RETAINED_LAYOUT_PATH
        if layout_file.exists() or layout_file.is_symlink():
            old_documents[RETAINED_LAYOUT_PATH] = _identity(
                _safe_path(root, RETAINED_LAYOUT_PATH).read_bytes()
            )
    for change in shim_changes:
        old_documents[change["path"]] = change["before_identity"]
    component_root = layout.wrapper_root
    lock_missing = False
    for path in (
        component_root / "component.lock.json",
        component_root / "component.resolution-audit.host.json",
    ):
        relative = path.relative_to(root).as_posix()
        resolved = _safe_path(root, relative, must_exist=False)
        if resolved.is_file():
            old_documents[relative] = _identity(resolved.read_bytes())
        else:
            old_documents[relative] = "missing"
            lock_missing = True
    lift_shift_state = _load_json(_safe_path(root, LIFT_SHIFT)).get("state")

    commands_changed = old_inventory.get("stages") != new_inventory.get("stages")
    changes_required = (
        old_inventory != new_inventory
        or wrapper_bytes != wrapper
        or project.definition.test_receipt_policy != expected_policy
        or project.definition.default_flavor_selectors != selectors
        or any(
            _safe_path(root, relative).read_bytes() != content.encode("utf-8")
            for relative, content in shim.items()
        )
        or _load_json(baseline_path).get("state") != "passed"
        or _load_json(parity_path).get("state") != "passed"
        or lift_shift_state != "passed"
        or lock_missing
    )

    if has_renewal:
        try:
            try:
                validated_rev = validated_project_authority_identity(
                    root, synchronize_source_intelligence=False
                )
            except ProjectValidationError:
                validated_rev = ContentIdentity.parse_uri(
                    str(review["authority_identity"])
                )
            prior_receipt = describe_prior_test_receipt(
                project, validated_authority_identity=validated_rev
            )
        except RetainedCommandRenewalError as exc:
            _translate_renewal_error(exc)
        old_policy = project.definition.test_receipt_policy
        will_invalidate = bool(commands_changed or changes_required)
        prior_receipt["will_become_stale"] = bool(
            prior_receipt["present"] and will_invalidate
        )
        command_renewal_section = {
            "selection_schema": COMMAND_SELECTION_SCHEMA,
            "selection": selection,
            "selection_identity": selection_identity,
            "selection_source": selection_source,
            "selection_file_identity": selection_file_identity,
            "owner": selection["owner"],
            "detected_commands": detected_commands,
            "detected_findings": detected_findings,
            "old_commands": old_commands_map,
            "proposed_commands": proposed_commands_map,
            "replaced_phases": replaced_phases,
            "retained_phases": retained_phases,
            "supporting_files": supporting_files,
            "working_directories": working_directories,
            "prior_evidence_invalidated": {
                "will_cease_to_be_current": will_invalidate,
                "old_inventory_identity": _identity(old_inventory),
                "old_baseline_identity": _identity(baseline_bytes),
                "old_parity_identity": _identity(parity_bytes),
                "old_wrapper_identity": _identity(wrapper_bytes),
                "old_policy_identity": (
                    old_policy.identity.uri if old_policy is not None else None
                ),
                "new_policy_identity": expected_policy.identity.uri,
                "prior_test_receipt": prior_receipt,
                "historical_evidence_preserved": True,
                "conversion_stage_advanced": False,
                "semantic_acceptance_granted": False,
            },
        }
    plan: dict[str, Any] = {
        "schema": PLAN_SCHEMA_V2 if has_renewal else PLAN_SCHEMA,
        "project_id": project.definition.project_id,
        "wrapper_component": layout.wrapper_component,
        "implementation": implementation_relative,
        "conversion_authority": conversion,
        "old_documents": old_documents,
        "old_inventory_identity": _identity(old_inventory),
        "new_inventory": new_inventory,
        "new_inventory_identity": _identity(new_inventory),
        "retained_stage_ids": list(retained_stage_ids),
        "source_tree": source_tree,
        "new_wrapper_identity": _identity(wrapper),
        "new_shim_identities": {
            relative: _identity(content.encode("utf-8"))
            for relative, content in shim.items()
        },
        "shim_authority_changes": shim_changes,
        "preserved_authority_inputs": preserved_inputs.to_dict(),
        "old_authority_identity": review["authority_identity"],
        "new_policy": expected_policy.to_dict(),
        "new_default_flavor_selectors": list(selectors),
        "qualification": {
            "worker_id": (
                execution_worker.worker_id if execution_worker is not None else "local"
            ),
            "worker_identity": (
                execution_worker.identity.uri if execution_worker is not None else None
            ),
            "worker_catalog_identity": (
                worker_catalog_identity.uri
                if worker_catalog_identity is not None
                else None
            ),
            "timeout_seconds": timeout_seconds,
            "runtime_requirements": list(
                retained_harness_runtime_requirements(
                    new_inventory,
                    source_root=implementation,
                )
            ),
        },
        "commands_changed": commands_changed,
        "changes_required": changes_required,
        "authority_review": document,
    }
    if has_renewal:
        plan["layout"] = owner_binding
        plan["source_members"] = source_members
        plan["command_renewal"] = command_renewal_section
        plan["writes"] = False
        plan["execution_performed"] = False
    plan["plan_identity"] = _identity(plan)
    if has_renewal:
        try:
            validate_retained_harness_readmission_plan(plan)
        except RetainedCommandRenewalError as exc:
            _translate_renewal_error(exc)
    return plan


def _baseline_report(
    inventory: dict[str, Any],
    *,
    implementation: Path,
    timeout_seconds: int,
    worker: ExecutionWorker | None,
    worker_catalog_identity: ContentIdentity | None,
    plan_identity: ContentIdentity,
    project_id: str,
    executor: RetainedHarnessSshExecutor,
) -> dict[str, Any]:
    if worker is None:
        with tempfile.TemporaryDirectory(prefix="litai-readmit-direct-") as directory:
            execution_root = Path(directory) / "legacy"
            copy_retained_source_tree(
                implementation, execution_root, inventory["source_scope"]
            )
            return execute_harness_baseline(
                inventory,
                legacy_root=execution_root,
                timeout_seconds=timeout_seconds,
                run_baseline=True,
            )
    assert worker_catalog_identity is not None
    observed = observe_retained_tree(implementation, inventory["source_scope"])[
        "source_tree"
    ]
    result = executor.execute(
        worker,
        project_id=project_id,
        project_revision_identity=plan_identity,
        worker_catalog_identity=worker_catalog_identity,
        runner_identity=retained_harness_runner_identity(inventory),
        lifecycle_request_identity=canonical_identity(
            {"operation": "retained-harness.readmit", "phase": "direct"}
        ),
        inventory=inventory,
        inventory_bytes=canonical_json_bytes(inventory),
        source_root=implementation,
        source_identity=ContentIdentity.parse_uri(str(observed["identity"])),
        timeout_seconds=timeout_seconds,
        cwd=implementation,
    )
    phases = [dict(item) for item in result.phases]
    return {
        "schema": HARNESS_BASELINE_SCHEMA,
        "state": "passed",
        "timeout_seconds": timeout_seconds,
        "diagnostic_limit_chars": HARNESS_DIAGNOSTIC_CHARS,
        "source_scope": inventory["source_scope"],
        "legacy_source_tree_before": observed,
        "legacy_source_tree_after": observed,
        "phases": phases,
        "phase_count": len(phases),
        "ci": {
            **classify_ci(inventory["findings"], inventory["commands"]),
            "state": "recorded",
        },
        "execution_worker_identity": worker.identity.uri,
        "platform": result.platform,
    }


def _parity_inventory(inventory: dict[str, Any], source_root: Path) -> dict[str, Any]:
    stages = []
    for stage in inventory["stages"]:
        if stage["id"].split(".", 1)[0] not in {"build", "test", "package", "ci"}:
            continue
        stages.append(
            {
                **stage,
                "command": (
                    f"make -f {HARNESS_WRAPPER_FILENAME} {stage['id']} "
                    "LITAI_LEGACY=legacy"
                ),
                "cwd": ".",
                "evidence": HARNESS_WRAPPER_FILENAME,
            }
        )
    commands = {
        stage["id"]: {
            key: value
            for key, value in stage.items()
            if key in {"command", "cost", "cwd", "evidence", "id"}
        }
        for stage in stages
    }
    rebound = {**inventory, "stages": stages, "commands": commands}
    source_scope = inventory.get("source_scope")
    source_paths = source_scope.get("paths") if isinstance(source_scope, dict) else None
    if not isinstance(source_paths, list) or any(
        not isinstance(path, str) for path in source_paths
    ):
        raise ValueError("retained parity source scope is invalid")
    # The wrapper projection is intentionally outside Git. Its filesystem scan
    # still excludes newly generated output, but must not reinterpret paths the
    # direct Git-visible baseline already admitted (for example include/build/*).
    rebound["source_scope"] = capture_retained_source_scope(
        source_root,
        required_paths=(
            HARNESS_WRAPPER_FILENAME,
            *(f"legacy/{path}" for path in source_paths),
        ),
    )
    return rebound


def _parity_report(
    inventory: dict[str, Any],
    baseline: dict[str, Any],
    wrapper: bytes,
    *,
    implementation: Path,
    timeout_seconds: int,
    worker: ExecutionWorker | None,
    worker_catalog_identity: ContentIdentity | None,
    plan_identity: ContentIdentity,
    project_id: str,
    executor: RetainedHarnessSshExecutor,
) -> dict[str, Any]:
    if worker is None:
        with tempfile.TemporaryDirectory(prefix="litai-readmit-wrapper-") as directory:
            project_root = Path(directory)
            (project_root / HARNESS_WRAPPER_FILENAME).write_bytes(wrapper)
            return execute_harness_wrapper_parity(
                inventory,
                baseline,
                project_root=project_root,
                legacy_root=implementation,
                timeout_seconds=timeout_seconds,
            )
    assert worker_catalog_identity is not None
    with tempfile.TemporaryDirectory(prefix="litai-readmit-wrapper-") as directory:
        source_root = Path(directory)
        legacy = source_root / "legacy"
        copy_retained_source_tree(implementation, legacy, inventory["source_scope"])
        (source_root / HARNESS_WRAPPER_FILENAME).write_bytes(wrapper)
        parity_inventory = _parity_inventory(inventory, source_root)
        observed = observe_retained_tree(source_root, parity_inventory["source_scope"])[
            "source_tree"
        ]
        source_capture_attempts = 0
        while True:
            source_capture_attempts += 1
            try:
                result = executor.execute(
                    worker,
                    project_id=project_id,
                    project_revision_identity=plan_identity,
                    worker_catalog_identity=worker_catalog_identity,
                    runner_identity=retained_harness_runner_identity(parity_inventory),
                    lifecycle_request_identity=canonical_identity(
                        {
                            "operation": "retained-harness.readmit",
                            "phase": "wrapper",
                        }
                    ),
                    inventory=parity_inventory,
                    inventory_bytes=canonical_json_bytes(parity_inventory),
                    source_root=source_root,
                    source_identity=ContentIdentity.parse_uri(
                        str(observed["identity"])
                    ),
                    timeout_seconds=timeout_seconds,
                    cwd=implementation,
                )
                break
            except RetainedHarnessRemoteError as exc:
                if (
                    exc.code != "retained_receipt.remote_source_capture_failed"
                    or source_capture_attempts >= _PARITY_SOURCE_CAPTURE_ATTEMPTS
                ):
                    raise
    direct = {
        item["phase"]: item
        for item in baseline["phases"]
        if isinstance(item, dict) and isinstance(item.get("phase"), str)
    }
    phases: list[dict[str, Any]] = []
    for item in result.phases:
        compared = direct.get(item["phase"])
        equal = (
            compared is not None
            and item["exit_code"] == compared.get("exit_code")
            and item["timed_out"] == compared.get("timed_out")
            and item.get("test_collection") == compared.get("test_collection")
        )
        phases.append(
            {
                **item,
                "baseline_source_tree": compared.get("source_tree")
                if compared
                else None,
                "parity": equal,
            }
        )
        if not equal:
            _fail(
                "wrapper_parity_failed",
                "generated wrapper differs from direct execution",
            )
    return {
        "schema": HARNESS_PARITY_SCHEMA,
        "state": "passed",
        "baseline_schema": baseline["schema"],
        "timeout_seconds": timeout_seconds,
        "diagnostic_limit_chars": HARNESS_DIAGNOSTIC_CHARS,
        "phases": phases,
        "phase_count": len(phases),
        "source_capture_attempts": source_capture_attempts,
        "execution_worker_identity": worker.identity.uri,
        "platform": result.platform,
    }


def _history_evidence(
    root: Path,
    *,
    plan_identity: ContentIdentity,
    before: dict[str, bytes],
) -> tuple[Path, bool]:
    history_root = _safe_path(
        root,
        f"{HISTORY}/{plan_identity.digest}.evidence",
        must_exist=False,
    )
    if history_root.exists():
        if not history_root.is_dir() or any(
            _safe_path(history_root, relative).read_bytes() != content
            for relative, content in before.items()
        ):
            _fail("history_collision", "prior-evidence history has different bytes")
        return history_root, False
    staging = Path(
        tempfile.mkdtemp(
            prefix=f".{plan_identity.digest}.",
            dir=history_root.parent,
        )
    )
    try:
        for relative, content in before.items():
            destination = staging.joinpath(*PurePosixPath(relative).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        os.replace(staging, history_root)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return history_root, True


def _direct_file_matches(path: Path, expected: bytes) -> bool:
    """True only if `path` is a direct regular file matching `expected`."""

    try:
        node = path.lstat()
    except OSError:
        return False
    if stat_is_link_or_reparse(node) or not stat.S_ISREG(node.st_mode):
        return False
    try:
        return path.read_bytes() == expected
    except OSError:
        return False


def _rollback_publication(
    *,
    paths: dict[str, Path],
    written: dict[str, bytes],
    before: dict[str, bytes | None],
    history: Path,
    history_bytes: bytes,
    created_history: bool,
    evidence_history: Path,
    created_evidence_history: bool,
    original_exc: BaseException,
) -> None:
    """Restore only still-owned exact bytes/nodes; preserve concurrent/foreign edits."""

    unresolved: list[str] = []
    for name, content in reversed(tuple(written.items())):
        target = paths[name]
        if _direct_file_matches(target, content):
            try:
                prior = before.get(name)
                if prior is None:
                    target.unlink()
                else:
                    FilesystemConversionAuthorityStore._atomic_write(target, prior)
            except OSError:
                unresolved.append(name)
        else:
            unresolved.append(name)
    if created_history:
        if _direct_file_matches(history, history_bytes):
            try:
                history.unlink()
            except OSError:
                unresolved.append(history.name)
        else:
            unresolved.append(history.name)
    if created_evidence_history and evidence_history.exists():
        if evidence_history.is_symlink() or not evidence_history.is_dir():
            unresolved.append(evidence_history.name)
        else:
            expected_files = {
                PurePosixPath(relative): content
                for relative, content in before.items()
                if content is not None
            }
            for relative_path, expected_bytes in expected_files.items():
                destination = evidence_history.joinpath(*relative_path.parts)
                if _direct_file_matches(destination, expected_bytes):
                    try:
                        destination.unlink()
                    except OSError:
                        unresolved.append(
                            f"{evidence_history.name}/{relative_path.as_posix()}"
                        )
                elif destination.exists() or destination.is_symlink():
                    unresolved.append(
                        f"{evidence_history.name}/{relative_path.as_posix()}"
                    )
            for root_dir, dirs, files in os.walk(evidence_history, topdown=False):
                current = Path(root_dir)
                for filename in files:
                    rel = (current / filename).relative_to(evidence_history).as_posix()
                    unresolved.append(f"{evidence_history.name}/{rel}")
                for dirname in dirs:
                    sub = current / dirname
                    if sub.is_symlink():
                        rel = sub.relative_to(evidence_history).as_posix()
                        unresolved.append(f"{evidence_history.name}/{rel}")
                        continue
                    try:
                        sub.rmdir()
                    except OSError:
                        pass
            try:
                evidence_history.rmdir()
            except OSError:
                if not any(
                    item.startswith(f"{evidence_history.name}/") for item in unresolved
                ):
                    unresolved.append(evidence_history.name)
    if unresolved:
        unique_unresolved = sorted(set(unresolved))
        raise RetainedHarnessReadmissionError(
            "recovery_incomplete",
            "rollback preserved concurrent or foreign modifications and left "
            f"unresolved paths ({', '.join(unique_unresolved)}) after failure: "
            f"{original_exc}",
        ) from original_exc


def _verify_prior_test_receipt_unchanged(
    root: Path,
    prior_receipt: dict[str, Any],
) -> None:
    """Confirm the configured prior test receipt was never edited or replaced."""

    relative = prior_receipt.get("path")
    if not isinstance(relative, str) or not relative:
        return
    target = root.joinpath(*PurePosixPath(relative).parts)
    if target.is_symlink():
        _fail(
            "prior_receipt_changed",
            f"prior test receipt became a symbolic link: {relative}",
        )
    if prior_receipt.get("present"):
        if not target.is_file():
            _fail(
                "prior_receipt_changed",
                f"prior test receipt was removed during renewal: {relative}",
            )
        if _identity(target.read_bytes()) != prior_receipt.get("bytes_identity"):
            _fail(
                "prior_receipt_changed",
                f"prior test receipt bytes changed during renewal: {relative}",
            )
    elif target.exists():
        _fail(
            "prior_receipt_changed",
            f"prior test receipt appeared during renewal: {relative}",
        )


def _require_renewed_executable_phases_passed(
    plan: dict[str, Any],
    baseline: dict[str, Any],
    parity: dict[str, Any],
) -> None:
    """Refuse skipped or omitted qualification for any renewed executable phase."""

    if baseline.get("state") != "passed" or parity.get("state") != "passed":
        _fail(
            "baseline_unqualified",
            "renewed retained harness must pass direct baseline and wrapper parity",
        )
    baseline_phases = {
        str(item["phase"]): item
        for item in baseline.get("phases", ())
        if isinstance(item, dict) and isinstance(item.get("phase"), str)
    }
    parity_phases = {
        str(item["phase"]): item
        for item in parity.get("phases", ())
        if isinstance(item, dict) and isinstance(item.get("phase"), str)
    }
    renewal = plan["command_renewal"]
    for entry in renewal["selection"]["commands"]:
        phase = entry["id"]
        if phase not in EXECUTABLE_RENEWABLE_PHASES:
            continue
        direct = baseline_phases.get(phase)
        wrapped = parity_phases.get(phase)
        if direct is None or wrapped is None:
            _fail(
                "driver_unavailable",
                f"renewed executable phase did not run during qualification: {phase}",
            )
        if (
            direct.get("exit_code") != 0
            or direct.get("timed_out")
            or wrapped.get("exit_code") != 0
            or wrapped.get("timed_out")
            or not wrapped.get("parity")
        ):
            _fail(
                "baseline_unqualified",
                f"renewed executable phase did not pass direct and wrapper parity: "
                f"{phase}",
            )


def apply_retained_harness_readmission(
    selected: Path,
    *,
    expected_plan_identity: str,
    acknowledge: bool,
    timeout_seconds: int,
    execution_worker: ExecutionWorker | None,
    worker_catalog_identity: ContentIdentity | None,
    retained_stage_ids: tuple[str, ...] = (),
    remote_executor: RetainedHarnessSshExecutor | None = None,
    command_selection_path: Path | None = None,
    renew_commands: tuple[str, ...] = (),
    allow_host_execution: bool = False,
) -> dict[str, Any]:
    """Qualify and atomically publish one freshly re-inspected or renewed harness."""

    has_renewal = command_selection_path is not None or bool(renew_commands)
    if acknowledge is not True:
        _fail("acknowledgement_required", "readmission requires acknowledgement")
    if has_renewal and allow_host_execution is not True:
        _fail(
            "host_execution_required",
            "command renewal apply requires --allow-host-execution",
        )
    project = _load_readmission_project(selected)
    with _readmission_lifecycle_lock(project.root):
        plan = plan_retained_harness_readmission(
            project.root,
            execution_worker=execution_worker,
            worker_catalog_identity=worker_catalog_identity,
            timeout_seconds=timeout_seconds,
            retained_stage_ids=retained_stage_ids,
            command_selection_path=command_selection_path,
            renew_commands=renew_commands,
        )
        if plan["plan_identity"] != expected_plan_identity:
            _fail(
                "plan_stale",
                "source, command selection, or metadata changed after review",
            )
        if not plan["changes_required"]:
            return {**plan, "applied": False}
        root = project.root
        implementation = _layout(root).implementation_root
        inventory = plan["new_inventory"]
        wrapper = render_harness_wrapper(
            inventory, legacy_directory=plan["implementation"]
        ).encode("utf-8")
        executor = remote_executor or RetainedHarnessSshExecutor()
        plan_identity = ContentIdentity.parse_uri(plan["plan_identity"])
        preserved_inputs = _preserved_authority_inputs(
            root, wrapper_component=plan["wrapper_component"]
        )
        if preserved_inputs.to_dict() != plan["preserved_authority_inputs"]:
            _fail("plan_stale", "referenced authority changed before qualification")
        baseline = _baseline_report(
            inventory,
            implementation=implementation,
            timeout_seconds=timeout_seconds,
            worker=execution_worker,
            worker_catalog_identity=worker_catalog_identity,
            plan_identity=plan_identity,
            project_id=project.definition.project_id,
            executor=executor,
        )
        parity = _parity_report(
            inventory,
            baseline,
            wrapper,
            implementation=implementation,
            timeout_seconds=timeout_seconds,
            worker=execution_worker,
            worker_catalog_identity=worker_catalog_identity,
            plan_identity=plan_identity,
            project_id=project.definition.project_id,
            executor=executor,
        )
        if has_renewal:
            _require_renewed_executable_phases_passed(plan, baseline, parity)
        preserved_inputs.require_unchanged()
        review = FilesystemProjectValidationAdapter().documentation_review(
            root, include_test_receipt=False
        )
        if review["authority_identity"] != plan["old_authority_identity"]:
            _fail("plan_stale", "project authority changed during qualification")
        shim, _ = _readmitted_shim_authority(
            root, inventory, baseline, wrapper_component=plan["wrapper_component"]
        )
        paths = {
            INVENTORY: _safe_path(root, INVENTORY),
            BASELINE: _safe_path(root, BASELINE),
            PARITY: _safe_path(root, PARITY),
            LIFT_SHIFT: _safe_path(root, LIFT_SHIFT),
            HARNESS_WRAPPER_FILENAME: _safe_path(root, HARNESS_WRAPPER_FILENAME),
            "literate.project.json": _safe_path(root, "literate.project.json"),
            plan["authority_review"]: _safe_path(root, plan["authority_review"]),
        }
        layout_file = _safe_path(root, RETAINED_LAYOUT_PATH, must_exist=False)
        is_root_layout = plan["implementation"] == "." and layout_file.is_file()
        if is_root_layout:
            paths[RETAINED_LAYOUT_PATH] = layout_file
        for relative in shim:
            paths[relative] = _safe_path(root, relative)
        wrapper_component = plan["wrapper_component"]
        lock_paths = (
            f"{wrapper_component}/component.lock.json",
            f"{wrapper_component}/component.resolution-audit.host.json",
        )
        for relative in lock_paths:
            paths[relative] = _safe_path(root, relative, must_exist=False)
        before: dict[str, bytes | None] = {
            name: (path.read_bytes() if path.is_file() else None)
            for name, path in paths.items()
        }
        for name, content in before.items():
            if name not in plan["old_documents"]:
                continue
            expected_doc = plan["old_documents"][name]
            if content is None:
                if expected_doc != "missing":
                    _fail("plan_stale", "project metadata changed before publication")
            elif _identity(content) != expected_doc:
                _fail("plan_stale", "project metadata changed before publication")
        if has_renewal:
            try:
                if (
                    capture_source_members(
                        implementation, inventory["source_scope"]["paths"]
                    )
                    != plan["source_members"]
                ):
                    _fail("source_changed", "source changed during qualification")
                if (
                    capture_supporting_files(
                        implementation,
                        [
                            item["path"]
                            for item in plan["command_renewal"]["supporting_files"]
                        ],
                    )
                    != plan["command_renewal"]["supporting_files"]
                ):
                    _fail(
                        "supporting_file_changed",
                        "supporting build file changed during qualification",
                    )
                if command_selection_path is not None:
                    _sel, current_file_id = load_command_renewal_selection_file(
                        command_selection_path
                    )
                    if (
                        current_file_id
                        != plan["command_renewal"]["selection_file_identity"]
                    ):
                        _fail(
                            "plan_stale",
                            "command selection file changed during qualification",
                        )
            except RetainedCommandRenewalError as exc:
                _translate_renewal_error(exc)
            _verify_prior_test_receipt_unchanged(
                root,
                plan["command_renewal"]["prior_evidence_invalidated"][
                    "prior_test_receipt"
                ],
            )
            if RETAINED_LAYOUT_PATH in plan["old_documents"]:
                if (
                    _identity(_safe_path(root, RETAINED_LAYOUT_PATH).read_bytes())
                    != plan["old_documents"][RETAINED_LAYOUT_PATH]
                ):
                    _fail("plan_stale", "retained layout changed before publication")
        history = _safe_path(
            root,
            f"{HISTORY}/{plan_identity.digest}.json",
            must_exist=False,
        )
        history.parent.mkdir(parents=True, exist_ok=True)
        history_bytes = canonical_json_bytes(plan) + b"\n"
        try:
            readback = validate_retained_harness_readmission_plan(
                json.loads(history_bytes)
            )
            if readback != plan:
                _fail("plan_invalid", "serialized readmission plan failed read-back")
        except RetainedCommandRenewalError as exc:
            _translate_renewal_error(exc)
        created_history = False
        if history.exists():
            if history.read_bytes() != history_bytes:
                _fail("history_collision", "readmission history has different bytes")
        else:
            with history.open("xb") as stream:
                stream.write(history_bytes)
                stream.flush()
                os.fsync(stream.fileno())
            created_history = True
        evidence_history, created_evidence_history = _history_evidence(
            root,
            plan_identity=plan_identity,
            before={
                name: content
                for name, content in before.items()
                if content is not None and name != RETAINED_LAYOUT_PATH
            },
        )
        written: dict[str, bytes] = {}
        lift_shift_updated = False
        try:
            replacements = {
                INVENTORY: canonical_json_bytes(inventory) + b"\n",
                BASELINE: canonical_json_bytes(baseline) + b"\n",
                PARITY: canonical_json_bytes(parity) + b"\n",
                HARNESS_WRAPPER_FILENAME: wrapper,
                **{
                    relative: content.encode("utf-8")
                    for relative, content in shim.items()
                },
            }
            for name, content in replacements.items():
                FilesystemConversionAuthorityStore._atomic_write(paths[name], content)
                written[name] = content
            store = ProjectConfigurationStore(root)
            snapshot = store.read()
            updated = store.update(
                snapshot,
                replace(
                    snapshot.definition,
                    test_receipt_policy=retained_harness_receipt_policy(inventory),
                    default_flavor_selectors=tuple(
                        plan["new_default_flavor_selectors"]
                    ),
                ),
            )
            written["literate.project.json"] = updated.content
            from literate_ai.adapters.component_lock_commands import (
                _component_locks_from_args,
            )

            try:
                lock_result, lock_status = _component_locks_from_args(
                    Namespace(
                        component=str(root / wrapper_component),
                        target="host",
                        flavor_root=[],
                        flavor=[],
                        check=False,
                        diff=False,
                        large_review=None,
                    )
                )
            finally:
                for relative in lock_paths:
                    if paths[relative].is_file():
                        current = paths[relative].read_bytes()
                        if current != before[relative]:
                            written[relative] = current
            if lock_status != 0:
                _fail(
                    "lock_reconciliation_failed",
                    f"component lock reconciliation failed: {lock_result}",
                )
            old_lift_shift = json.loads(before[LIFT_SHIFT])
            updated_lift_shift = dict(old_lift_shift)
            if updated_lift_shift.get("state") == "relocated-unqualified":
                updated_lift_shift["state"] = "passed"
                updated_lift_shift.pop("requalification_required", None)
                updated_lift_shift["readmitted_parity_identity"] = _identity(parity)
                lift_shift_updated = True
            if is_root_layout:
                current_decl = RetainedLayoutDeclaration.from_dict(
                    json.loads(before[RETAINED_LAYOUT_PATH])
                )
                extra_owned = {
                    history.relative_to(root).as_posix(),
                    *(
                        item.relative_to(root).as_posix()
                        for item in evidence_history.rglob("*")
                        if item.is_file()
                    ),
                    *(relative for relative in lock_paths if paths[relative].is_file()),
                }
                updated_owned = sorted(
                    set(current_decl.framework_owned_paths) | extra_owned
                )
                updated_decl = RetainedLayoutDeclaration(
                    wrapper_component=current_decl.wrapper_component,
                    implementation_directory=current_decl.implementation_directory,
                    framework_owned_paths=tuple(updated_owned),
                    previous_layout_identity=current_decl.previous_layout_identity,
                )
                decl_bytes = canonical_json_bytes(updated_decl.to_dict()) + b"\n"
                if decl_bytes != before[RETAINED_LAYOUT_PATH]:
                    FilesystemConversionAuthorityStore._atomic_write(
                        paths[RETAINED_LAYOUT_PATH], decl_bytes
                    )
                    written[RETAINED_LAYOUT_PATH] = decl_bytes
                if updated_lift_shift.get("layout_identity") != updated_decl.identity:
                    updated_lift_shift["layout_identity"] = updated_decl.identity
                    lift_shift_updated = True
            if lift_shift_updated:
                lift_bytes = canonical_json_bytes(updated_lift_shift) + b"\n"
                FilesystemConversionAuthorityStore._atomic_write(
                    paths[LIFT_SHIFT], lift_bytes
                )
                written[LIFT_SHIFT] = lift_bytes
            review = FilesystemProjectValidationAdapter().documentation_review(
                root, include_test_receipt=False
            )
            review_name = plan["authority_review"]
            review_content = AUTHORITY_REVIEW_MARKER.sub(
                review["expected_marker"].encode("utf-8"),
                before[review_name],
                count=1,
            )
            written[review_name] = review_content
            record_project_authority_review(root)
            preserved_inputs.require_unchanged()
            required_paths = tuple(
                sorted(
                    {
                        stage["evidence"]
                        for stage in inventory["stages"]
                        if isinstance(stage.get("evidence"), str)
                        and stage["evidence"]
                        and stage["evidence"] != "."
                    }
                )
            )
            refreshed_project = load_project(root)
            refreshed_layout = _layout(root)
            excluded_files = refreshed_layout.effective_excluded_files(
                refreshed_project
            )
            current_scope = capture_retained_source_scope(
                implementation,
                required_paths=required_paths,
                excluded_files=excluded_files,
            )
            current_source_tree = observe_retained_tree(
                implementation,
                current_scope,
                excluded_files=excluded_files,
            )["source_tree"]
            if (
                current_scope != inventory["source_scope"]
                or current_source_tree != plan["source_tree"]
            ):
                _fail("source_changed", "source changed during readmission")
            if has_renewal:
                try:
                    if (
                        capture_source_members(
                            implementation, inventory["source_scope"]["paths"]
                        )
                        != plan["source_members"]
                    ):
                        _fail("source_changed", "source changed during publication")
                    if (
                        capture_supporting_files(
                            implementation,
                            [
                                item["path"]
                                for item in plan["command_renewal"]["supporting_files"]
                            ],
                        )
                        != plan["command_renewal"]["supporting_files"]
                    ):
                        _fail(
                            "supporting_file_changed",
                            "supporting build file changed during publication",
                        )
                except RetainedCommandRenewalError as exc:
                    _translate_renewal_error(exc)
                _verify_prior_test_receipt_unchanged(
                    root,
                    plan["command_renewal"]["prior_evidence_invalidated"][
                        "prior_test_receipt"
                    ],
                )
            if (
                _identity(_safe_path(root, CONVERSION_AUTHORITY_FILE).read_bytes())
                != plan["old_documents"][CONVERSION_AUTHORITY_FILE]
            ):
                _fail(
                    "historical_evidence_changed",
                    "conversion authority or lift-and-shift evidence changed",
                )
            if not lift_shift_updated and (
                _identity(_safe_path(root, LIFT_SHIFT).read_bytes())
                != plan["old_documents"][LIFT_SHIFT]
            ):
                _fail(
                    "historical_evidence_changed",
                    "conversion authority or lift-and-shift evidence changed",
                )
            if (
                RETAINED_LAYOUT_PATH in plan["old_documents"]
                and RETAINED_LAYOUT_PATH not in written
            ):
                if (
                    _identity(_safe_path(root, RETAINED_LAYOUT_PATH).read_bytes())
                    != plan["old_documents"][RETAINED_LAYOUT_PATH]
                ):
                    _fail(
                        "historical_evidence_changed",
                        "retained layout evidence changed during publication",
                    )
        except BaseException as exc:
            _rollback_publication(
                paths=paths,
                written=written,
                before=before,
                history=history,
                history_bytes=history_bytes,
                created_history=created_history,
                evidence_history=evidence_history,
                created_evidence_history=created_evidence_history,
                original_exc=exc,
            )
            raise
        return {
            **plan,
            "applied": True,
            "history": history.relative_to(root).as_posix(),
            "prior_evidence_history": evidence_history.relative_to(root).as_posix(),
            "baseline_identity": _identity(baseline),
            "parity_identity": _identity(parity),
        }


__all__ = [
    "BASELINE",
    "COMMAND_SELECTION_SCHEMA",
    "HISTORY",
    "INVENTORY",
    "LIFT_SHIFT",
    "PARITY",
    "PLAN_SCHEMA",
    "PLAN_SCHEMA_V2",
    "RetainedHarnessReadmissionError",
    "apply_retained_harness_readmission",
    "load_retained_harness_readmission_record",
    "plan_retained_harness_readmission",
    "validate_retained_harness_readmission_plan",
]
