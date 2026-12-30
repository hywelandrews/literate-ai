"""Canonical project initialization and validation commands."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from literate_ai.adapters.component_lock_application import (
    ProjectComponentLockSetError,
    current_rebuild_project_authority_identity,
)
from literate_ai.adapters.documentation_update import (
    DocumentationUpdateError,
    apply_documentation_update,
    plan_documentation_update,
)
from literate_ai.adapters.execution_dispatch import (
    ExecutionDispatchAdapterError,
    load_execution_worker_catalog,
)
from literate_ai.adapters.harness_inventory import (
    HARNESS_COMMAND_TIMEOUT_SECONDS,
    HARNESS_DIAGNOSTIC_CHARS,
    HARNESS_DIAGNOSTIC_ENVIRONMENT,
)
from literate_ai.adapters.harness_workspace import (
    HarnessWorkspaceError,
    harness_workspace_link_evidence,
    resolve_harness_workspace_links,
)
from literate_ai.adapters.project_initialization import (
    KNOWN_FLAVOR_SELECTORS,
    FilesystemProjectInitializationAdapter,
    ProjectInitializationError,
    apply_init_flavor_defaults,
    detect_repo_flavors,
    plan_convert,
    record_project_authority_review,
)
from literate_ai.adapters.project_reparenting import (
    FilesystemRepositoryReparentAdapter,
    RepositoryReparentError,
)
from literate_ai.adapters.project_update_apply import apply_project_update
from literate_ai.adapters.project_update_conflicts import (
    enrich_conflict_files,
    framework_conflict_diffs,
    lineage_conflict_diffs,
)
from literate_ai.adapters.project_update_reviews import (
    ConflictReviewError,
    review_update_conflicts,
)
from literate_ai.adapters.project_update_work_items import (
    DEFAULT_QUEUE_PATH,
    ProjectUpdateWorkItemError,
    record_work_items,
)
from literate_ai.adapters.project_updates import (
    FilesystemProjectUpdateAdapter,
    ProjectUpdateError,
)
from literate_ai.adapters.project_validation import (
    PROJECT_VALIDATION_SCHEMA,
    FilesystemProjectValidationAdapter,
    ProjectValidationError,
    validate_project,
)
from literate_ai.adapters.project_validation import (
    validated_project_authority_identity as adapter_project_authority_identity,
)
from literate_ai.adapters.repository_catalogs import (
    RepositoryCatalogError,
    plan_inherited_catalogs,
)
from literate_ai.adapters.repository_lineage import (
    FilesystemRepositoryLineageStore,
    GitRepositoryLineageError,
    GitRepositorySnapshotProvider,
    RepositoryLineageStoreError,
    default_repository_lineage_cache_root,
    repository_parent_reference,
)
from literate_ai.adapters.repository_updates import (
    FilesystemRepositoryUpdateAdapter,
    RepositoryUpdateError,
    prospective_catalog_update_contents,
)
from literate_ai.adapters.retained_evidence_migration import (
    migrate_retained_evidence,
)
from literate_ai.adapters.retained_harness_receipts import (
    RetainedHarnessReceiptError,
    load_known_failure_report,
    run_retained_harness_receipt,
)
from literate_ai.adapters.standard_lifecycle_binding import (
    observe_installed_framework_distribution,
    observe_installed_framework_origin,
)
from literate_ai.adapters.user_assets import (
    UserAssetPathError,
    resolve_worker_config_path,
)
from literate_ai.application.project_update_work_items import (
    project_update_work_items,
)
from literate_ai.application.project_updates import ProjectUpdateService
from literate_ai.application.repository_lineage import (
    RepositoryLineageResolutionError,
    resolve_repository_lineage,
)
from literate_ai.application.repository_parent_follow import (
    is_exact_git_object_id,
    next_release_line,
    parent_selector_kind,
)
from literate_ai.contracts import (
    ContentIdentity,
    ContractValidationError,
    ExecutionWorker,
    ProjectUpdateClassification,
    RepositoryParentReference,
    RepositoryParentSelection,
    SourceIntelligenceStage,
    SourceIntelligenceStageStatus,
)
from literate_ai.diagnostics import report_progress
from literate_ai.project_source_index import (
    CodeGraphProjectSourceIntelligence,
    ProjectSourceIntelligenceError,
    on_demand_codegraph_policy,
)
from literate_ai.projects import (
    PROJECT_FILENAME,
    ProjectConfigurationStore,
    ProjectError,
    discover_project,
    validate_project_structure,
)
from literate_ai.test_receipts import (
    check_project_test_receipt,
    require_current_project_test_receipt,
    update_project_test_receipt,
)

from .errors import CLI_ERROR_MESSAGE_CHARS, CliFailure
from .repository_fetch_deadlines import repository_fetch_deadlines_from_args

PROJECT_INITIALIZATION_SCHEMA = "literate-ai/project-initialization@6"


def project_lifecycle_from_args(args) -> dict[str, Any]:
    """Plan or apply a reviewed Standard binding or parent-registry refresh."""

    from literate_ai.adapters.native_project_updates import (
        apply_registered_native_registry_refresh,
        apply_registered_standard_rebind,
        plan_registered_native_registry_refresh,
        plan_registered_standard_rebind,
        registered_parent_for_child,
    )
    from literate_ai.application.standard_lifecycle_rebind import (
        StandardLifecycleRebindError,
        apply_standard_lifecycle_rebind,
        plan_standard_lifecycle_rebind,
    )

    try:
        subcommand = getattr(args, "project_lifecycle_command", "rebind-standard")
        if subcommand == "refresh-native-registry":
            parent = getattr(args, "registered_parent", None)
            if not parent:
                raise CliFailure(
                    "standard_rebind.registered_parent_required",
                    "refresh-native-registry requires --registered-parent PROJECT",
                )
            if args.apply:
                if args.output is not None:
                    raise CliFailure(
                        "standard_rebind.output_unexpected",
                        "--output is accepted only while planning",
                    )
                if args.plan is None:
                    raise CliFailure(
                        "standard_rebind.plan_required",
                        "--apply requires the reviewed registry refresh plan path",
                    )
                plan_path = Path(args.plan)
                if plan_path.is_symlink() or not plan_path.is_file():
                    raise CliFailure(
                        "standard_rebind.plan_unavailable",
                        "reviewed registry refresh plan is unavailable or unsafe",
                    )
                try:
                    raw = plan_path.read_bytes()
                    if not raw or len(raw) > 1024 * 1024:
                        raise ValueError
                    plan = json.loads(raw)
                except (
                    OSError,
                    UnicodeError,
                    json.JSONDecodeError,
                    ValueError,
                ) as exc:
                    raise CliFailure(
                        "standard_rebind.plan_invalid",
                        "reviewed registry refresh plan is invalid",
                    ) from exc
                if not isinstance(plan, dict):
                    raise CliFailure(
                        "standard_rebind.plan_invalid",
                        "reviewed registry refresh plan must be a JSON object",
                    )
                return apply_registered_native_registry_refresh(
                    Path(parent),
                    Path(args.project),
                    plan,
                    authorize_refresh=bool(getattr(args, "authorize_refresh", False)),
                )
            if args.plan is not None:
                raise CliFailure(
                    "standard_rebind.plan_unexpected",
                    "a plan path is accepted only with --apply",
                )
            if getattr(args, "authorize_refresh", False):
                raise CliFailure(
                    "standard_rebind.authorization_unexpected",
                    "--authorize-refresh is accepted only with --apply",
                )
            result = plan_registered_native_registry_refresh(
                Path(parent),
                Path(args.project),
            )
            if args.output is not None:
                output = Path(args.output)
                try:
                    output_parent = output.parent.resolve(strict=True)
                    if (
                        output.exists()
                        or output.is_symlink()
                        or not output_parent.is_dir()
                    ):
                        raise OSError
                    descriptor = os.open(
                        output_parent / output.name,
                        os.O_WRONLY
                        | os.O_CREAT
                        | os.O_EXCL
                        | getattr(os, "O_BINARY", 0),
                        0o600,
                    )
                    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                        json.dump(result, stream, indent=2)
                        stream.write("\n")
                except OSError as exc:
                    raise CliFailure(
                        "standard_rebind.output_unavailable",
                        "registry refresh plan output must be a new file in an "
                        "existing directory",
                    ) from exc
                result["output"] = str(output_parent / output.name)
            return result

        parent = getattr(args, "registered_parent", None)
        if parent is None and registered_parent_for_child(Path(args.project)):
            raise CliFailure(
                "standard_rebind.registered_parent_required",
                "registered native child updates require --registered-parent PROJECT",
            )
        if args.apply:
            if args.output is not None:
                raise CliFailure(
                    "standard_rebind.output_unexpected",
                    "--output is accepted only while planning",
                )
            if args.plan is None:
                raise CliFailure(
                    "standard_rebind.plan_required",
                    "--apply requires the reviewed rebind plan path",
                )
            plan_path = Path(args.plan)
            if plan_path.is_symlink() or not plan_path.is_file():
                raise CliFailure(
                    "standard_rebind.plan_unavailable",
                    "reviewed rebind plan is unavailable or unsafe",
                )
            try:
                raw = plan_path.read_bytes()
                if not raw or len(raw) > 1024 * 1024:
                    raise ValueError
                plan = json.loads(raw)
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
                raise CliFailure(
                    "standard_rebind.plan_invalid",
                    "reviewed rebind plan is invalid",
                ) from exc
            if not isinstance(plan, dict):
                raise CliFailure(
                    "standard_rebind.plan_invalid",
                    "reviewed rebind plan must be a JSON object",
                )
            apply = apply_standard_lifecycle_rebind
            positional = (Path(args.project), plan)
            if parent is not None:
                apply = apply_registered_standard_rebind
                positional = (Path(parent), Path(args.project), plan)
            return apply(
                *positional,
                authorize_rebind=args.authorize_rebind,
                distribution_observer=observe_installed_framework_distribution,
                origin_observer=observe_installed_framework_origin,
            )
        if args.plan is not None:
            raise CliFailure(
                "standard_rebind.plan_unexpected",
                "a plan path is accepted only with --apply",
            )
        if args.authorize_rebind:
            raise CliFailure(
                "standard_rebind.authorization_unexpected",
                "--authorize-rebind is accepted only with --apply",
            )
        planner = plan_standard_lifecycle_rebind
        positional = (Path(args.project),)
        if parent is not None:
            planner = plan_registered_standard_rebind
            positional = (Path(parent), Path(args.project))
        result = planner(
            *positional,
            distribution_observer=observe_installed_framework_distribution,
            origin_observer=observe_installed_framework_origin,
        )
        if args.output is not None:
            output = Path(args.output)
            try:
                parent = output.parent.resolve(strict=True)
                if output.exists() or output.is_symlink() or not parent.is_dir():
                    raise OSError
                descriptor = os.open(
                    parent / output.name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                    0o600,
                )
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    json.dump(result, stream, indent=2)
                    stream.write("\n")
            except OSError as exc:
                raise CliFailure(
                    "standard_rebind.output_unavailable",
                    "rebind plan output must be a new file in an existing directory",
                ) from exc
            result["output"] = str(parent / output.name)
        return result
    except StandardLifecycleRebindError as exc:
        raise CliFailure(exc.code, exc.message) from exc


def _repository_fetch_provider(args) -> GitRepositorySnapshotProvider:
    deadlines = repository_fetch_deadlines_from_args(args)
    return GitRepositorySnapshotProvider(
        default_repository_lineage_cache_root(),
        deadline_policy=deadlines.policy,
        deadline_provenance=deadlines.provenance,
        deadline_field_provenance=deadlines.field_provenance,
    )


def _flavor_diagnostic() -> str:
    lines = [
        "  +" + name + " (" + axis + ")"
        for name, axis in sorted(KNOWN_FLAVOR_SELECTORS.items())
    ]
    return "known selectors:\n" + "\n".join(lines)


def init_project_from_args(args) -> dict[str, Any]:
    convert = getattr(args, "convert", False)
    convert_plan = getattr(args, "convert_plan", False)
    run_baseline = getattr(args, "run_baseline", False)
    configured_baseline_timeout = getattr(args, "baseline_timeout_seconds", None)
    if configured_baseline_timeout is not None and not convert:
        raise CliFailure(
            "project.convert_timeout_requires_convert",
            "--baseline-timeout-seconds requires --convert",
        )
    baseline_timeout_seconds = (
        HARNESS_COMMAND_TIMEOUT_SECONDS
        if configured_baseline_timeout is None
        else configured_baseline_timeout
    )
    configured_diagnostic_chars = getattr(args, "baseline_diagnostic_chars", None)
    if configured_diagnostic_chars is not None and not convert:
        raise CliFailure(
            "project.convert_diagnostic_limit_requires_convert",
            "--baseline-diagnostic-chars requires --convert",
        )
    environment_diagnostic_chars = (
        os.environ.get(HARNESS_DIAGNOSTIC_ENVIRONMENT, "").strip()
        if convert and configured_diagnostic_chars is None
        else ""
    )
    if environment_diagnostic_chars:
        try:
            baseline_diagnostic_chars = int(environment_diagnostic_chars)
        except ValueError as exc:
            raise CliFailure(
                "project.convert_diagnostic_limit_invalid",
                f"{HARNESS_DIAGNOSTIC_ENVIRONMENT} must be an integer",
            ) from exc
    else:
        baseline_diagnostic_chars = (
            HARNESS_DIAGNOSTIC_CHARS
            if configured_diagnostic_chars is None
            else configured_diagnostic_chars
        )
    raw_workspace_links = tuple(getattr(args, "harness_workspace_link", ()))
    if raw_workspace_links and not convert:
        raise CliFailure(
            "harness.workspace_links_require_convert",
            "--harness-workspace-link requires --convert",
        )
    try:
        harness_workspace_links = (
            resolve_harness_workspace_links(
                raw_workspace_links,
                base=Path.cwd(),
                project_root=Path(args.path),
            )
            if raw_workspace_links
            else ()
        )
    except HarnessWorkspaceError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    explicit_build_command = getattr(args, "retained_build_command", None)
    if explicit_build_command is not None and not convert:
        raise CliFailure(
            "project.convert_build_command_requires_convert",
            "--retained-build-command requires --convert",
        )
    implementation_directory = getattr(args, "implementation_directory", None)
    wrapper_component = getattr(args, "wrapper_component", None)
    if (
        implementation_directory is not None or wrapper_component is not None
    ) and not convert:
        raise CliFailure(
            "project.convert_layout_requires_convert",
            "--implementation-directory and --wrapper-component require --convert",
        )
    allow_unready = getattr(args, "allow_unready", False)
    source_intelligence_provider = getattr(args, "source_intelligence_provider", "none")
    from literate_ai.diagnostics import debug_stage

    stage_name = "convert" if convert else "init"
    if source_intelligence_provider not in {"none", "codegraph-cli"}:
        raise CliFailure(
            "project.init_source_intelligence_unsupported",
            "source-intelligence provider must be none or codegraph-cli",
        )
    raw_agent_entrypoints = getattr(args, "agent_entrypoints", None)
    selected_agent_entrypoints: tuple[str, ...] | None = None
    if raw_agent_entrypoints is not None:
        from literate_ai.adapters.project_scaffold_placement import _ROOT_DELEGATES

        expanded: list[str] = []
        for entry in raw_agent_entrypoints:
            for token in str(entry).split(","):
                item = token.strip()
                if not item or item == "none":
                    continue
                if item == "all":
                    expanded.extend(_ROOT_DELEGATES)
                else:
                    expanded.append(item)
        invalid_entrypoints = [item for item in expanded if item not in _ROOT_DELEGATES]
        if invalid_entrypoints:
            raise CliFailure(
                "project.init_agent_entrypoints_invalid",
                "unsupported --agent-entrypoints value(s): "
                + ", ".join(repr(item) for item in invalid_entrypoints),
            )
        selected_agent_entrypoints = tuple(
            item for item in _ROOT_DELEGATES if item in set(expanded)
        )
    if convert_plan:
        if not convert:
            raise CliFailure(
                "project.convert_plan_requires_convert",
                "litai init --plan requires --convert",
            )
        try:
            with debug_stage(stage_name, path=str(args.path)):
                report = plan_convert(
                    Path(args.path),
                    default_branch=getattr(args, "default_branch", None),
                    implementation_directory=implementation_directory,
                    wrapper_component=wrapper_component,
                    explicit_build_command=explicit_build_command,
                    agent_entrypoints=selected_agent_entrypoints,
                )
                if harness_workspace_links:
                    report["workspace_links"] = harness_workspace_link_evidence(
                        harness_workspace_links
                    )
                return report
        except ProjectInitializationError as exc:
            raise CliFailure(exc.code, exc.message) from exc
    flavor_selectors: tuple[str, ...] | None = None
    if hasattr(args, "flavors"):
        # Called from the `litai init` command context (not the promote flow).
        raw = args.flavors or []
        if convert and not raw:
            # Auto-detect from the repo when --convert is given without --flavor.
            raw = detect_repo_flavors(Path(args.path))
        unknown = [f for f in raw if f.lstrip("+") not in KNOWN_FLAVOR_SELECTORS]
        if unknown:
            raise CliFailure(
                "project.init_flavor_unknown",
                "unknown flavor selector(s): "
                + ", ".join(repr(f) for f in unknown)
                + "; "
                + _flavor_diagnostic(),
            )
        flavor_selectors = apply_init_flavor_defaults(raw)
    repository_from = getattr(args, "repository_from", None)
    parent_selection = getattr(args, "parent_selection", None)
    if parent_selection is not None and not isinstance(
        parent_selection, RepositoryParentSelection
    ):
        raise CliFailure(
            "project.init_parent_selection_invalid",
            "internal parent selection must be a RepositoryParentSelection",
        )
    if repository_from is not None:
        if parent_selection is not None:
            raise CliFailure(
                "project.init_parent_selection_conflict",
                "an internal parent selection cannot be combined with --from",
            )
        try:
            parent_selection = RepositoryParentSelection.inherit(
                (repository_parent_reference(repository_from, base=Path.cwd()),)
            )
        except GitRepositoryLineageError as exc:
            raise CliFailure(exc.code, exc.message) from exc
    provider = _repository_fetch_provider(args)
    try:
        with debug_stage(stage_name, path=str(args.path)):
            initialized = FilesystemProjectInitializationAdapter(
                repository_lineage_resolver=lambda selection: (
                    resolve_repository_lineage(selection, provider)
                ),
                repository_catalog_planner=lambda lineage: plan_inherited_catalogs(
                    lineage, provider
                ),
            ).initialize(
                Path(args.path),
                project_id=args.project_id,
                profile=args.profile,
                source_intelligence_provider=source_intelligence_provider,
                empty=getattr(args, "empty", False),
                project_type=getattr(args, "project_type", None),
                bootstrap_tools=not getattr(args, "no_tool_bootstrap", False),
                flavor_selectors=flavor_selectors,
                convert=convert,
                run_baseline=run_baseline,
                baseline_timeout_seconds=baseline_timeout_seconds,
                baseline_diagnostic_chars=baseline_diagnostic_chars,
                harness_workspace_links=harness_workspace_links,
                allow_unready=allow_unready,
                parent_selection=parent_selection,
                authoring_override=getattr(args, "authoring_override", None),
                default_branch=getattr(args, "default_branch", None),
                root_plan=(
                    Path(args.root_plan).expanduser()
                    if getattr(args, "root_plan", None) is not None
                    else None
                ),
                explicit_build_command=explicit_build_command,
                implementation_directory=implementation_directory,
                wrapper_component=wrapper_component,
                agent_entrypoints=selected_agent_entrypoints,
            )
    except ProjectInitializationError as exc:
        if convert and exc.code in {
            "project.convert_ci_failed",
            "project.convert_legacy_gate_failed",
            "project.convert_wrapper_parity_failed",
            "project.convert_lift_shift_failed",
            "project.convert_lift_shift_recovery_failed",
            "project.convert_rollback_failed",
        }:
            raise CliFailure(
                exc.code,
                exc.message,
                message_limit=baseline_diagnostic_chars + CLI_ERROR_MESSAGE_CHARS,
            ) from exc
        raise CliFailure(exc.code, exc.message) from exc
    return {
        "schema": PROJECT_INITIALIZATION_SCHEMA,
        "project_id": initialized["project_id"],
        "project_identity": initialized["project_identity"],
        "project_authority_identity": initialized["project_authority_identity"],
        "profile": initialized["profile"],
        "project_type": initialized.get("project_type"),
        "source_intelligence": initialized["source_intelligence"],
        "tool_bootstrap": initialized["tool_bootstrap"],
        "prerequisites": initialized.get("prerequisites"),
        "created": initialized["created"],
        "preserved": initialized.get("preserved", []),
        "detected_languages": initialized.get("detected_languages", []),
        "initialization_origin": initialized["initialization_origin"],
        "initialization_baseline": initialized["initialization_baseline"],
        "repository_parent": initialized["repository_parent"],
        "repository_lineage": initialized["repository_lineage"],
        "repository_fetch_deadline": provider.deadline_evidence,
        "inherited_catalogs": initialized["inherited_catalogs"],
        "catalogs": initialized["catalogs"],
        "initial_lock": initialized["initial_lock"],
        "standard_binding": initialized["standard_binding"],
        "test_matrix": initialized["test_matrix"],
        "monorepo_components": initialized.get("monorepo_components"),
        "conversion_authority": initialized.get("conversion_authority"),
    }


def validate_project_from_args(args) -> dict[str, Any]:
    try:
        return validate_project(
            Path(args.path),
            require_authority_review=False,
            synchronize_source_intelligence=False,
        )
    except ProjectValidationError as exc:
        raise CliFailure(exc.code, exc.message) from exc


def mac_project_contract_from_args(args) -> dict[str, Any]:
    """Project MAC runner authority without resolving dependencies a second time."""

    from literate_ai.adapters.mac_project_contract import (
        MacProjectContractError,
        write_mac_repository_contract,
    )

    loaded = discover_project(Path(args.project))
    if loaded is None:
        raise CliFailure(
            "project.not_found", f"no {PROJECT_FILENAME} found from {args.project}"
        )
    try:
        result = write_mac_repository_contract(
            Path(args.resolved_bom),
            project_root=loaded.root,
            project=loaded.definition.project_id,
            platforms=tuple(args.platform),
            bootstrap_command=args.bootstrap_command,
            test_command=args.test_command,
            bootstrap_creates=tuple(args.bootstrap_creates),
        )
    except MacProjectContractError as exc:
        raise CliFailure(exc.code, str(exc)) from exc
    return {
        **result,
        "project": loaded.definition.project_id,
        "written": [".mac/project.yaml", ".mac/project.contract.json"],
    }


def _parent_selector_reports(lineage) -> list[dict[str, object]]:
    selected = {item.repository_url for item in lineage.selection.parents}
    reports = []
    for node in lineage.nodes:
        if node.repository_url not in selected:
            continue
        kind = parent_selector_kind(node.requested_revision)
        reports.append(
            {
                "repository_url": node.repository_url,
                "requested_revision": node.requested_revision,
                "resolved_revision": node.resolved_revision,
                "kind": kind,
                "pinned": kind == "exact-commit",
            }
        )
    return reports


def _requested_follow_revision(
    args, parent, provider: GitRepositorySnapshotProvider
) -> str:
    follow_ref = getattr(args, "follow_ref", None)
    unpin = bool(getattr(args, "unpin", False))
    allow_major = bool(getattr(args, "allow_major", False))
    selected = sum(bool(item) for item in (follow_ref, unpin, allow_major))
    if selected == 0:
        return parent.requested_revision
    if selected > 1:
        raise CliFailure(
            "cli.usage",
            "use only one of --follow-ref, --unpin, or --allow-major",
        )
    if unpin:
        if not is_exact_git_object_id(parent.requested_revision):
            raise CliFailure(
                "repository_update.parent_not_pinned",
                "parent requested_revision is already a moving selector; "
                "use --follow-ref to change it",
            )
        return "HEAD"
    if follow_ref:
        try:
            return RepositoryParentReference(
                parent.repository_url, str(follow_ref)
            ).requested_revision
        except ValueError as exc:
            raise CliFailure(
                "repository_lineage.source_invalid",
                "follow-ref is not a safe Git revision selector",
            ) from exc
    heads = provider.list_remote_heads(parent.repository_url)
    chosen = next_release_line(parent.requested_revision, heads)
    if chosen is None:
        raise CliFailure(
            "repository_update.no_newer_release_line",
            "no newer release/X.Y.x line is available; already at the moving tip "
            "or no release branches were advertised",
        )
    return chosen


def _attach_update_conflict_evidence(
    args,
    root: Path,
    value: dict[str, Any],
    framework_plan,
    lineage_update,
) -> None:
    """Add display-only ours/theirs diffs, and optional plan-only reviews."""

    framework_diffs = framework_conflict_diffs(root, framework_plan)
    lineage_diffs = lineage_conflict_diffs(root, lineage_update)
    value["framework"]["conflict_diffs"] = framework_diffs
    value["repository_lineage"]["conflict_diffs"] = lineage_diffs
    value["framework"]["files"] = enrich_conflict_files(
        list(value["framework"].get("files") or []), framework_diffs
    )
    value["repository_lineage"]["files"] = enrich_conflict_files(
        list(value["repository_lineage"].get("files") or []), lineage_diffs
    )
    if not getattr(args, "review_conflicts", False):
        return
    try:
        value["conflict_reviews"] = review_update_conflicts(
            [*framework_diffs, *lineage_diffs]
        )
    except ConflictReviewError as exc:
        raise CliFailure(exc.code, exc.message) from exc


def _update_native_project(args, project) -> dict[str, Any]:
    """Use the ordinary three-way update owner for the minimal native profile."""
    from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock
    from literate_ai.adapters.project_initialization import INITIALIZATION_BASELINE_FILE
    from literate_ai.adapters.project_update_apply import apply_project_update
    from literate_ai.adapters.project_updates import _read_contract
    from literate_ai.adapters.skill_mixins import (
        SkillMixinError,
        apply_skill_mixins_update,
        mixin_protected_paths,
        plan_skill_mixins_update,
    )
    from literate_ai.adapters.update_merge import load_resolutions
    from literate_ai.contracts import ProjectInitializationBaseline, canonical_identity
    from literate_ai.projects import ProjectConfigurationStore

    mixin_owned = mixin_protected_paths(project.root)
    always_unsupported = (
        "record_work_items",
        "follow",
        "allow_minor",
        "allow_major",
    )
    no_mixin_unsupported = (
        "take_upstream",
        "keep_local",
        "review_conflicts",
    )
    unsupported = (
        always_unsupported
        if mixin_owned
        else (*no_mixin_unsupported, *always_unsupported)
    )
    if any(getattr(args, name, None) for name in unsupported):
        raise CliFailure(
            "project.native_update_options",
            "Native template updates do not change parent selectors "
            "or create generation work",
        )
    try:
        baseline = _read_contract(
            project.root, INITIALIZATION_BASELINE_FILE, ProjectInitializationBaseline
        )
        if baseline.profile != "native":
            raise ProjectUpdateError(
                "project.native_profile_required",
                "Contained root updates require the native bootstrap profile",
            )
        deadlines = repository_fetch_deadlines_from_args(args)
        mixin_plan = plan_skill_mixins_update(
            project.root, deadline_policy=deadlines.policy
        )
        adapter = FilesystemProjectUpdateAdapter(protected_paths=mixin_owned)
        plan = adapter.plan(project.root)
        identity = canonical_identity(plan.to_dict()).uri
        framework_payload = plan.to_dict()
        framework_diffs = framework_conflict_diffs(project.root, plan)
        framework_payload["conflict_diffs"] = framework_diffs
        framework_payload["files"] = enrich_conflict_files(
            list(framework_payload.get("files") or []), framework_diffs
        )
        value: dict[str, Any] = {
            "schema": "literate-ai/native-project-update@1",
            "mode": "read-only-plan",
            "framework": framework_payload,
            "plan_identity": identity,
            "apply_supported": True,
            "source_moved": bool(mixin_plan.source_moved) if mixin_plan else False,
            "authority_review_required": False,
        }
        if mixin_plan is not None:
            value["skill_mixins"] = mixin_plan.to_dict()
        if not getattr(args, "apply", False):
            return value
        take_upstream = frozenset(getattr(args, "take_upstream", ()) or ())
        keep_local = frozenset(getattr(args, "keep_local", ()) or ())
        all_files = (
            (*plan.files, *mixin_plan.files) if mixin_plan is not None else plan.files
        )
        resolutions = load_resolutions(getattr(args, "resolutions", None), all_files)
        framework_paths = {item.path for item in plan.files}
        framework_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path in framework_paths
        }
        mixin_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path not in framework_paths
        }
        if mixin_plan is not None:
            unresolved_mixins = [
                item.path
                for item in mixin_plan.files
                if item.classification is ProjectUpdateClassification.CONFLICT
                and item.path not in take_upstream
                and item.path not in keep_local
                and item.path not in mixin_resolutions
            ]
            if unresolved_mixins:
                raise SkillMixinError(
                    "skill_mixin.conflict",
                    "unresolved skill-mixin merge conflicts: "
                    + ", ".join(sorted(unresolved_mixins)),
                )
        with (
            ProjectConfigurationStore.layout_lock(project.root),
            project_lifecycle_lock(project.root, operation="native-update"),
        ):
            current = adapter.plan(project.root)
            if canonical_identity(current.to_dict()).uri != identity:
                raise ProjectUpdateError(
                    "project.update_plan_changed",
                    "Native update inputs changed before apply",
                )
            applied = apply_project_update(
                plan,
                project.root,
                adopt_added=bool(getattr(args, "adopt_added", False)),
                resolutions=framework_resolutions,
                validator=lambda root: FilesystemProjectValidationAdapter().validate(
                    root,
                    require_authority_review=False,
                    include_test_receipt=False,
                ),
            )
            if mixin_plan is not None:
                mixin_applied = apply_skill_mixins_update(
                    project.root,
                    mixin_plan,
                    adopt_added=bool(getattr(args, "adopt_added", False)),
                    take_upstream=take_upstream,
                    keep_local=keep_local,
                    resolutions=mixin_resolutions,
                    validator=lambda r: FilesystemProjectValidationAdapter().validate(
                        r,
                        require_authority_review=False,
                        include_test_receipt=False,
                    ),
                )
                value["skill_mixins"]["applied"] = mixin_applied
        value.update(
            mode="applied",
            application=applied.to_dict(),
            authority_review_required=False,
        )
        return value
    except (ProjectUpdateError, SkillMixinError) as exc:
        raise CliFailure(exc.code, exc.message) from exc


def _update_contained_generated_root_project(
    args, project, selection, lineage, *, layout_migration: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Plan or apply framework template updates on a contained root derived project."""
    from literate_ai.adapters.skill_mixins import (
        SkillMixinError,
        apply_skill_mixins_update,
        mixin_protected_paths,
        plan_skill_mixins_update,
    )
    from literate_ai.adapters.update_merge import load_resolutions
    from literate_ai.contracts import canonical_identity

    try:
        mixin_owned = mixin_protected_paths(project.root)
        deadlines = repository_fetch_deadlines_from_args(args)
        mixin_plan = plan_skill_mixins_update(
            project.root, deadline_policy=deadlines.policy
        )
        adapter = FilesystemProjectUpdateAdapter(
            protected_paths=mixin_owned,
            adopt_added=bool(getattr(args, "adopt_added", False)),
        )
        plan = adapter.plan(project.root)
        identity = canonical_identity(plan.to_dict()).uri
        has_updates = any(
            item.classification
            not in {
                ProjectUpdateClassification.UNCHANGED,
                ProjectUpdateClassification.PRESERVED_DYNAMIC,
            }
            for item in plan.files
        )
        framework_payload = plan.to_dict()
        framework_diffs = framework_conflict_diffs(project.root, plan)
        framework_payload["conflict_diffs"] = framework_diffs
        framework_payload["files"] = enrich_conflict_files(
            list(framework_payload.get("files") or []), framework_diffs
        )
        value: dict[str, Any] = {
            "schema": "literate-ai/contained-project-update@1",
            "mode": "read-only-plan",
            "framework": framework_payload,
            "plan_identity": identity,
            "repository_parent_identity": selection.identity.uri,
            "repository_lineage_identity": lineage.identity.uri,
            "changed": has_updates
            or layout_migration is not None
            or (
                mixin_plan is not None
                and (mixin_plan.has_changes or mixin_plan.source_moved)
            ),
            "source_moved": bool(mixin_plan.source_moved) if mixin_plan else False,
            "apply_supported": True,
            "authority_review_required": False,
        }
        if mixin_plan is not None:
            value["skill_mixins"] = mixin_plan.to_dict()
        if layout_migration is not None:
            value["layout_migration"] = layout_migration
        if getattr(args, "review_conflicts", False):
            try:
                value["conflict_reviews"] = review_update_conflicts(framework_diffs)
            except ConflictReviewError as exc:
                raise CliFailure(exc.code, exc.message) from exc
        if not getattr(args, "apply", False):
            return value
        take_upstream = frozenset(getattr(args, "take_upstream", ()) or ())
        keep_local = frozenset(getattr(args, "keep_local", ()) or ())
        all_files = (
            (*plan.files, *mixin_plan.files) if mixin_plan is not None else plan.files
        )
        resolutions = load_resolutions(getattr(args, "resolutions", None), all_files)
        framework_paths = {item.path for item in plan.files}
        framework_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path in framework_paths
        }
        mixin_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path not in framework_paths
        }
        if mixin_plan is not None:
            unresolved_mixins = [
                item.path
                for item in mixin_plan.files
                if item.classification is ProjectUpdateClassification.CONFLICT
                and item.path not in take_upstream
                and item.path not in keep_local
                and item.path not in mixin_resolutions
            ]
            if unresolved_mixins:
                raise SkillMixinError(
                    "skill_mixin.conflict",
                    "unresolved skill-mixin merge conflicts: "
                    + ", ".join(sorted(unresolved_mixins)),
                )
        applied = apply_project_update(
            plan,
            project.root,
            adopt_added=bool(getattr(args, "adopt_added", False)),
            resolutions=framework_resolutions,
            validator=lambda candidate: validate_project(
                candidate,
                require_authority_review=False,
                synchronize_source_intelligence=True,
            ),
        )
        value["framework"]["applied"] = applied.to_dict()
        if mixin_plan is not None:
            mixin_applied = apply_skill_mixins_update(
                project.root,
                mixin_plan,
                adopt_added=bool(getattr(args, "adopt_added", False)),
                take_upstream=take_upstream,
                keep_local=keep_local,
                resolutions=mixin_resolutions,
                validator=lambda candidate: validate_project(
                    candidate,
                    require_authority_review=False,
                    synchronize_source_intelligence=True,
                ),
            )
            value["skill_mixins"]["applied"] = mixin_applied
        if layout_migration is not None or applied.applied or applied.adopted:
            from literate_ai.adapters.derived_layout_migration import (
                _renew_migrated_component_locks,
            )

            _renew_migrated_component_locks(project.root)
        value["mode"] = "applied"
        return value
    except (ProjectUpdateError, SkillMixinError) as exc:
        raise CliFailure(exc.code, exc.message) from exc


def update_project_from_args(args) -> dict[str, Any]:
    """Plan a three-way initialized-project update; optionally record advisory items.

    The plan stays read-only. ``--record-work-items`` also appends queue entries for
    upstream deltas, which is a separate explicit act: it records decisions to make,
    never framework file changes to apply.
    """
    from literate_ai.adapters.derived_layout_migration import (
        apply_derived_layout_migration,
        commit_derived_layout_migration_journal,
        has_derived_migration_journal,
        has_stray_top_level_litai_files,
        is_legacy_derived_root_project,
        plan_derived_layout_migration,
        rollback_derived_layout_migration_journal,
    )
    from literate_ai.adapters.project_layout_planning import ProjectLayoutPlanError

    take_upstream = frozenset(getattr(args, "take_upstream", ()) or ())
    keep_local = frozenset(getattr(args, "keep_local", ()) or ())
    if (
        take_upstream or keep_local or getattr(args, "resolutions", None)
    ) and not getattr(args, "apply", False):
        raise CliFailure(
            "repository_update.resolution_requires_apply",
            "--take-upstream, --keep-local and --resolutions are explicit "
            "transaction decisions "
            "and require --apply",
        )
    try:
        target_path = Path(args.path).resolve()
        if target_path.is_file():
            target_path = target_path.parent
        for candidate in (target_path, *target_path.parents):
            if has_derived_migration_journal(candidate):
                raise CliFailure(
                    "project.layout.dirty_state",
                    "interrupted layout migration journal is present; run "
                    "`litai project layout recover` before running `litai update`",
                )
        project = discover_project(Path(args.path))
        if project is None:
            raise CliFailure(
                "project.not_found", f"no {PROJECT_FILENAME} found from {args.path}"
            )
        if has_derived_migration_journal(project.root):
            raise CliFailure(
                "project.layout.dirty_state",
                "interrupted layout migration journal is present; run "
                "`litai project layout recover` before running `litai update`",
            )
        report_progress("Loading recorded parent lineage")
        selection, lineage = FilesystemRepositoryLineageStore(project.root).load()
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except RepositoryLineageStoreError as exc:
        raise CliFailure(exc.code, exc.message) from exc

    legacy_migration_plan: dict[str, Any] | None = None
    layout_migration_applied: dict[str, Any] | None = None
    layout_migration_staged = False
    if is_legacy_derived_root_project(project.root) or has_stray_top_level_litai_files(
        project.root
    ):
        try:
            report_progress("Planning automatic litai/ layout migration")
            legacy_migration_plan = plan_derived_layout_migration(project.root)
        except (
            ProjectLayoutPlanError,
            ProjectError,
            RepositoryLineageStoreError,
        ) as exc:
            raise CliFailure(exc.code, str(exc)) from exc

    def stage_legacy_layout_migration() -> None:
        nonlocal layout_migration_applied, layout_migration_staged
        nonlocal take_upstream, keep_local, project, selection, lineage
        assert legacy_migration_plan is not None
        try:
            report_progress("Migrating legacy root layout into litai/")
            layout_migration_applied = apply_derived_layout_migration(
                project.root,
                legacy_migration_plan["plan_identity"],
                acknowledge=True,
                retain_journal=True,
            )
            layout_migration_staged = True
            moved_map = {
                item["source"]: item["destination"]
                for item in layout_migration_applied.get("moves", ())
            }
            take_upstream = frozenset(
                moved_map.get(path, path) for path in take_upstream
            )
            keep_local = frozenset(moved_map.get(path, path) for path in keep_local)
            project = discover_project(project.root)
            assert project is not None
            selection, lineage = FilesystemRepositoryLineageStore(project.root).load()
        except (
            ProjectLayoutPlanError,
            ProjectError,
            RepositoryLineageStoreError,
        ) as exc:
            raise CliFailure(exc.code, str(exc)) from exc

    def rollback_staged_layout_migration() -> None:
        nonlocal layout_migration_staged
        if not layout_migration_staged:
            return
        assert layout_migration_applied is not None
        layout_migration_staged = False
        try:
            rollback_derived_layout_migration_journal(
                project.root,
                layout_migration_applied["plan_identity"],
            )
        except (ProjectLayoutPlanError, OSError) as rollback_error:
            raise CliFailure(
                "repository_update.rollback_failed",
                "composite project update failed and its staged litai/ layout "
                f"migration could not be rolled back: {rollback_error}",
            ) from rollback_error

    def commit_staged_layout_migration() -> None:
        nonlocal layout_migration_staged
        if not layout_migration_staged:
            return
        assert layout_migration_applied is not None
        commit_derived_layout_migration_journal(
            project.root,
            layout_migration_applied["plan_identity"],
        )
        layout_migration_staged = False

    if not selection.parents:
        if legacy_migration_plan is not None and getattr(args, "apply", False):
            stage_legacy_layout_migration()
            try:
                result = _update_contained_generated_root_project(
                    args,
                    project,
                    selection,
                    lineage,
                    layout_migration=layout_migration_applied,
                )
            except BaseException:
                rollback_staged_layout_migration()
                raise
            commit_staged_layout_migration()
            return result
        if project.definition.framework_directory == "litai":
            from literate_ai.adapters.project_initialization import (
                INITIALIZATION_BASELINE_FILE,
            )
            from literate_ai.adapters.project_updates import _read_contract
            from literate_ai.contracts import ProjectInitializationBaseline

            try:
                baseline = _read_contract(
                    project.root,
                    INITIALIZATION_BASELINE_FILE,
                    ProjectInitializationBaseline,
                )
            except (ProjectError, ProjectUpdateError) as exc:
                raise CliFailure(exc.code, exc.message) from exc
            if baseline.profile == "native":
                return _update_native_project(args, project)
            return _update_contained_generated_root_project(
                args,
                project,
                selection,
                lineage,
                layout_migration=layout_migration_applied,
            )
        provider = _repository_fetch_provider(args)
        if legacy_migration_plan is not None:
            return {
                "schema": "literate-ai/contained-project-update@1",
                "mode": "read-only-plan",
                "reason": "legacy-root-layout-requires-litai-migration",
                "layout_migration": legacy_migration_plan,
                "repository_parent_identity": selection.identity.uri,
                "repository_lineage_identity": lineage.identity.uri,
                "changed": True,
                "apply_supported": True,
                "authority_review_required": False,
                "repository_fetch_deadline": provider.deadline_evidence,
            }
        from literate_ai.adapters.skill_mixins import (
            SkillMixinError,
            apply_skill_mixins_update,
            plan_skill_mixins_update,
        )
        from literate_ai.adapters.update_merge import load_resolutions

        try:
            mixin_plan = plan_skill_mixins_update(
                project.root,
                deadline_policy=repository_fetch_deadlines_from_args(args).policy,
            )
        except SkillMixinError as exc:
            raise CliFailure(exc.code, exc.message) from exc
        if mixin_plan is not None:
            result: dict[str, Any] = {
                "schema": "literate-ai/skill-mixin-project-update@1",
                "mode": "read-only-plan",
                "skill_mixins": mixin_plan.to_dict(),
                "repository_parent_identity": selection.identity.uri,
                "repository_lineage_identity": lineage.identity.uri,
                "changed": mixin_plan.has_changes or mixin_plan.source_moved,
                "source_moved": mixin_plan.source_moved,
                "apply_supported": True,
                "authority_review_required": False,
                "repository_fetch_deadline": provider.deadline_evidence,
            }
            if not getattr(args, "apply", False):
                return result
            try:
                resolutions = load_resolutions(
                    getattr(args, "resolutions", None), mixin_plan.files
                )
                mixin_applied = apply_skill_mixins_update(
                    project.root,
                    mixin_plan,
                    adopt_added=bool(getattr(args, "adopt_added", False)),
                    take_upstream=take_upstream,
                    keep_local=keep_local,
                    resolutions=resolutions,
                    validator=lambda candidate: validate_project(
                        candidate,
                        require_authority_review=False,
                        synchronize_source_intelligence=True,
                    ),
                )
            except (SkillMixinError, ProjectUpdateError) as exc:
                raise CliFailure(exc.code, exc.message) from exc
            result["skill_mixins"]["applied"] = mixin_applied
            result["mode"] = "applied"
            return result
        return {
            "schema": "literate-ai/project-update-noop@1",
            "mode": "no-op",
            "reason": "explicit-root-repository-has-no-parent-chain",
            "repository_parent_identity": selection.identity.uri,
            "repository_lineage_identity": lineage.identity.uri,
            "changed": False,
            "authority_review_required": False,
            "repository_fetch_deadline": provider.deadline_evidence,
        }
    provider = _repository_fetch_provider(args)
    follow_revision = _requested_follow_revision(args, selection.parents[0], provider)
    follow_selection = None
    if follow_revision != selection.parents[0].requested_revision:
        if len(selection.parents) != 1:
            raise CliFailure(
                "repository_update.follow_requires_single_parent",
                "parent follow flags require exactly one direct parent",
            )
        follow_selection = RepositoryParentSelection.inherit(
            (
                RepositoryParentReference(
                    selection.parents[0].repository_url, follow_revision
                ),
            )
        )

    # Pre-flight upstream fetch, lineage resolution, and inherited catalog
    # planning BEFORE mutating a single file via `layout_migration`, so fetch
    # or remote-ref errors leave the repository completely untouched.
    preflight_lineage_cache: dict[object, object] = {}
    preflight_catalog_cache: dict[object, object] = {}
    if legacy_migration_plan is not None and getattr(args, "apply", False):
        target_selection = (
            follow_selection if follow_selection is not None else selection
        )
        try:
            report_progress(
                "Pre-flighting upstream parent lineage before layout migration"
            )
            preflight_lineage = resolve_repository_lineage(target_selection, provider)
            preflight_catalogs = plan_inherited_catalogs(preflight_lineage, provider)
        except (
            GitRepositoryLineageError,
            RepositoryLineageResolutionError,
            RepositoryCatalogError,
            ProjectError,
        ) as exc:
            raise CliFailure(exc.code, exc.message) from exc
        preflight_lineage_cache[target_selection] = preflight_lineage
        preflight_catalog_cache[preflight_lineage] = preflight_catalogs
        stage_legacy_layout_migration()

    def resolve_lineage_for_update(item):
        if item in preflight_lineage_cache:
            return preflight_lineage_cache[item]
        return resolve_repository_lineage(item, provider)

    def plan_catalogs_for_update(prospective):
        if prospective in preflight_catalog_cache:
            return preflight_catalog_cache[prospective]
        return plan_inherited_catalogs(prospective, provider)

    update_target_path = Path(args.path) if Path(args.path).exists() else project.root
    follow_applied: dict[str, object] | None = None
    reparent = None
    reparent_staged = False

    def rollback_staged_reparent() -> None:
        nonlocal reparent_staged
        if not reparent_staged:
            return
        assert reparent is not None and follow_plan is not None
        reparent_staged = False
        try:
            reparent.rollback_staged_update(update_target_path, follow_plan)
        except RepositoryReparentError as rollback_error:
            raise CliFailure(
                "repository_update.rollback_failed",
                "composite project update failed and its staged parent selector "
                "could not be rolled back",
            ) from rollback_error

    def rollback_staged_transaction() -> None:
        reparent_error: BaseException | None = None
        try:
            rollback_staged_reparent()
        except BaseException as exc:
            reparent_error = exc
        rollback_staged_layout_migration()
        if reparent_error is not None:
            raise reparent_error

    try:
        follow_plan = None
        if follow_selection is not None:
            report_progress(f"Planning parent-selector change to {follow_revision}")
            reparent = FilesystemRepositoryReparentAdapter(
                resolver=resolve_lineage_for_update
            )
            follow_plan = reparent.plan(update_target_path, follow_selection)
            if getattr(args, "apply", False):
                report_progress("Staging parent-selector change")
                follow_applied = reparent.apply(
                    update_target_path, follow_plan, validate_authority=False
                )
                reparent_staged = True
            else:
                follow_applied = None
        report_progress("Planning inherited catalog and framework updates")
        repository_updates = FilesystemRepositoryUpdateAdapter(
            lineage_resolver=resolve_lineage_for_update,
            catalog_planner=plan_catalogs_for_update,
            base_reader=provider.update_blobs,
        )
        if follow_plan is not None and not getattr(args, "apply", False):
            lineage_update = repository_updates.plan(
                update_target_path, reparent_plan=follow_plan
            )
        else:
            lineage_update = repository_updates.plan(update_target_path)
        from literate_ai.adapters.skill_mixins import (
            SkillMixinError,
            apply_skill_mixins_update,
            mixin_protected_paths,
            plan_skill_mixins_update,
        )

        mixin_owned = mixin_protected_paths(project.root)
        mixin_plan = plan_skill_mixins_update(
            project.root,
            deadline_policy=repository_fetch_deadlines_from_args(args).policy,
        )
        mixin_file_paths = (
            frozenset(item.path for item in mixin_plan.files)
            if mixin_plan is not None
            else frozenset()
        )
        lineage_take_upstream = take_upstream - mixin_file_paths
        mixin_take_upstream = take_upstream & mixin_file_paths
        lineage_keep_local = keep_local - mixin_file_paths
        mixin_keep_local = keep_local & mixin_file_paths

        conflict_paths = frozenset(
            item.path
            for item in lineage_update.contract.files
            if item.classification is ProjectUpdateClassification.CONFLICT
        )
        invalid_take_upstream = tuple(sorted(lineage_take_upstream - conflict_paths))
        if invalid_take_upstream:
            raise RepositoryUpdateError(
                "repository_update.take_upstream_not_conflict",
                "take-upstream paths must be planned inherited-catalog conflicts: "
                + ", ".join(invalid_take_upstream),
            )
        removable_paths = frozenset(
            item.path
            for item in lineage_update.contract.files
            if item.classification is ProjectUpdateClassification.UPSTREAM_ONLY
            and item.upstream_identity is None
        )
        invalid_keep_local = tuple(sorted(lineage_keep_local - removable_paths))
        if invalid_keep_local:
            raise RepositoryUpdateError(
                "repository_update.keep_local_not_removal",
                "keep-local paths must be planned inherited-catalog removals: "
                + ", ".join(invalid_keep_local),
            )
        protected_paths = mixin_owned | frozenset(
            item.path
            for item in lineage_update.contract.files
            if (
                (
                    item.classification
                    in {
                        ProjectUpdateClassification.UNCHANGED,
                        ProjectUpdateClassification.ALREADY_CURRENT,
                        ProjectUpdateClassification.LOCAL_ONLY,
                        ProjectUpdateClassification.CONFLICT,
                        ProjectUpdateClassification.PRESERVED_DYNAMIC,
                    }
                    and item.path not in lineage_take_upstream
                )
                or (
                    item.classification is ProjectUpdateClassification.UPSTREAM_ADDED
                    and not getattr(args, "adopt_added", False)
                )
                or item.path in lineage_keep_local
            )
        )
        report_progress("Classifying framework templates")
        # Resolve reviewed text choices before projecting the one complete
        # prospective catalog. The final returned plan always checks its closure.
        framework_plan = FilesystemProjectUpdateAdapter(
            protected_paths=protected_paths, base_reader=provider.update_blobs
        ).plan(update_target_path, check_compatibility=False)
        from literate_ai.adapters.update_merge import load_resolutions

        resolution_candidates = (
            (*framework_plan.files, *lineage_update.contract.files, *mixin_plan.files)
            if mixin_plan is not None
            else (*framework_plan.files, *lineage_update.contract.files)
        )
        resolutions = load_resolutions(
            getattr(args, "resolutions", None),
            resolution_candidates,
        )
        if set(resolutions) & (take_upstream | keep_local):
            raise ProjectUpdateError(
                "project.update_resolution_invalid",
                "a path has multiple resolution choices",
            )
        framework_paths = {item.path for item in framework_plan.files}
        framework_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path in framework_paths
        }
        lineage_paths = {item.path for item in lineage_update.contract.files}
        lineage_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path in lineage_paths
        }
        mixin_resolutions = {
            path: review
            for path, review in resolutions.items()
            if path in mixin_file_paths
        }

        def complete_framework_plan(root: Path):
            catalog_overrides = prospective_catalog_update_contents(
                root,
                lineage_update,
                adopt_added=getattr(args, "adopt_added", False),
                take_upstream=lineage_take_upstream,
                keep_local=lineage_keep_local,
                resolutions=lineage_resolutions,
            )
            return ProjectUpdateService(
                FilesystemProjectUpdateAdapter(
                    protected_paths=protected_paths,
                    base_reader=provider.update_blobs,
                    catalog_overrides=catalog_overrides,
                    adopt_added=getattr(args, "adopt_added", False),
                    resolutions=framework_resolutions,
                )
            ).plan(root)

        framework_plan = complete_framework_plan(project.root)
    except (
        ProjectUpdateError,
        RepositoryUpdateError,
        RepositoryReparentError,
        SkillMixinError,
    ) as exc:
        rollback_staged_transaction()
        raise CliFailure(exc.code, exc.message) from exc
    except BaseException:
        rollback_staged_transaction()
        raise
    reported_lineage = lineage
    if follow_plan is not None:
        reported_lineage = follow_plan.prospective_lineage
    value = {
        "schema": "literate-ai/composite-project-update@1",
        "mode": "read-only-plan",
        "framework": framework_plan.to_dict(),
        "repository_lineage": lineage_update.contract.to_dict(),
        "parent_selectors": _parent_selector_reports(reported_lineage),
        "changed": framework_plan.previous_origin != framework_plan.upstream_origin
        or lineage_update.contract.changed
        or follow_plan is not None
        or legacy_migration_plan is not None
        or layout_migration_applied is not None
        or (
            mixin_plan is not None
            and (mixin_plan.has_changes or mixin_plan.source_moved)
        ),
        "apply_supported": True,
        "repository_fetch_deadline": provider.deadline_evidence,
    }
    if mixin_plan is not None:
        value["skill_mixins"] = mixin_plan.to_dict()
    if layout_migration_applied is not None:
        value["layout_migration"] = layout_migration_applied
    elif legacy_migration_plan is not None:
        value["layout_migration"] = legacy_migration_plan
    if follow_plan is not None:
        value["follow"] = {
            "schema": "literate-ai/repository-parent-follow@1",
            "from": selection.parents[0].requested_revision,
            "to": follow_revision,
            "plan": follow_plan.to_dict(),
        }
        if getattr(args, "apply", False):
            value["follow"]["applied"] = follow_applied

    try:
        _attach_update_conflict_evidence(
            args, update_target_path.resolve(), value, framework_plan, lineage_update
        )
    except BaseException:
        rollback_staged_transaction()
        raise

    if getattr(args, "apply", False):
        try:
            report_progress("Applying inherited catalog updates")

            def preflight_complete_project(root: Path) -> None:
                current = complete_framework_plan(root)
                if current.identity == framework_plan.identity:
                    return
                previous = {
                    item.path: item.compatibility for item in framework_plan.files
                }
                for item in current.files:
                    if (
                        item.compatibility is not None
                        and item.compatibility != previous.get(item.path)
                    ):
                        raise ProjectUpdateError(*item.compatibility)
                raise ProjectUpdateError(
                    "project.update_local_changed",
                    "framework or skill catalog inputs changed; re-plan",
                )

            def finalize_complete_project(root: Path) -> None:
                nonlocal framework_plan, applied, evidence_migration, mixin_applied
                # Parent authority has precedence over distribution templates. Re-plan
                # after inherited catalogs settle, while retaining refused parent paths
                # as local authority, then validate the one complete prospective tree.
                framework_plan = ProjectUpdateService(
                    FilesystemProjectUpdateAdapter(
                        protected_paths=protected_paths,
                        base_reader=provider.update_blobs,
                        adopt_added=getattr(args, "adopt_added", False),
                        resolutions=framework_resolutions,
                    )
                ).plan(root)
                applied = apply_project_update(
                    framework_plan,
                    root,
                    adopt_added=getattr(args, "adopt_added", False),
                    resolutions={
                        item.path: resolutions[item.path]
                        for item in framework_plan.files
                        if item.path in resolutions
                    },
                    validator=lambda candidate: validate_project(
                        candidate,
                        require_authority_review=False,
                        synchronize_source_intelligence=True,
                    ),
                )
                if mixin_plan is not None:
                    mixin_applied = apply_skill_mixins_update(
                        root,
                        mixin_plan,
                        adopt_added=bool(getattr(args, "adopt_added", False)),
                        take_upstream=mixin_take_upstream,
                        keep_local=mixin_keep_local,
                        resolutions=mixin_resolutions,
                        validator=lambda candidate: validate_project(
                            candidate,
                            require_authority_review=False,
                            synchronize_source_intelligence=True,
                        ),
                    )
                # Retained-harness evidence recorded under an older release's
                # schema is not a template file the classifier above knows
                # about; migrate it narrowly so the 0.11.0 receipt front door
                # can read qualified 0.9.0 parity and source-scope evidence.
                evidence_migration = migrate_retained_evidence(root)

            applied = None
            evidence_migration = None
            mixin_applied = None
            if mixin_plan is not None:
                unresolved_mixins = [
                    item.path
                    for item in mixin_plan.files
                    if item.classification is ProjectUpdateClassification.CONFLICT
                    and item.path not in mixin_take_upstream
                    and item.path not in mixin_keep_local
                    and item.path not in mixin_resolutions
                ]
                if unresolved_mixins:
                    raise SkillMixinError(
                        "skill_mixin.conflict",
                        "unresolved skill-mixin merge conflicts: "
                        + ", ".join(sorted(unresolved_mixins)),
                    )
            repository_applied = repository_updates.apply(
                update_target_path,
                lineage_update,
                adopt_added=getattr(args, "adopt_added", False),
                take_upstream=lineage_take_upstream,
                keep_local=lineage_keep_local,
                finalizer=finalize_complete_project,
                preflight=preflight_complete_project,
                resolutions=lineage_resolutions,
            )
            assert applied is not None
            if layout_migration_applied is not None:
                from literate_ai.adapters.derived_layout_migration import (
                    _renew_migrated_component_locks,
                )

                _renew_migrated_component_locks(project.root)
            commit_staged_layout_migration()
        except (ProjectUpdateError, RepositoryUpdateError, SkillMixinError) as exc:
            rollback_staged_transaction()
            raise CliFailure(exc.code, exc.message) from exc
        except BaseException:
            rollback_staged_transaction()
            raise
        framework_diffs = value["framework"].get("conflict_diffs", [])
        value["framework"] = framework_plan.to_dict()
        value["framework"]["conflict_diffs"] = framework_diffs
        value["framework"]["files"] = enrich_conflict_files(
            value["framework"]["files"], framework_diffs
        )
        value["repository_lineage"]["applied"] = repository_applied.to_dict()
        value["repository_lineage"]["applied"]["merged"] = [
            item.path
            for item in lineage_update.contract.files
            if item.classification is ProjectUpdateClassification.MERGEABLE
            or resolutions.get(item.path, {}).get("decision") == "merge"
        ]
        value["repository_lineage"]["applied"]["resolutions"] = [
            {**resolutions[item.path], "applied": True}
            for item in lineage_update.contract.files
            if item.path in resolutions
        ]
        value["framework"]["applied"] = applied.to_dict()
        if mixin_applied is not None:
            value["skill_mixins"]["applied"] = mixin_applied
        if evidence_migration is not None and evidence_migration.migrated:
            value["retained_evidence_migration"] = evidence_migration.to_dict()
        value["mode"] = "applied"

    if not getattr(args, "record_work_items", False):
        return value

    items = project_update_work_items(framework_plan)
    value["work_items"] = [item.to_dict() for item in items]
    try:
        recorded = record_work_items(
            Path(args.path).resolve(),
            items,
            queue_path=getattr(args, "queue", DEFAULT_QUEUE_PATH),
        )
    except ProjectUpdateWorkItemError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    value["work_items_recorded"] = recorded.to_dict()
    if recorded.recorded:
        # The queue is a declared document, so appending to it invalidates the review
        # marker by design. Say so here rather than let the next gate surprise anyone.
        value["work_items_recorded"]["authority_review_required"] = False
    return value


def reparent_project_from_args(args) -> dict[str, Any]:
    """Plan, and only with ``--apply`` change, complete repository ancestry."""

    raw = args.parent.strip() if isinstance(args.parent, str) else ""
    if raw.casefold() == "none":
        prospective = RepositoryParentSelection.root()
    else:
        try:
            prospective = RepositoryParentSelection.inherit(
                (repository_parent_reference(raw, base=Path.cwd()),)
            )
        except GitRepositoryLineageError as exc:
            raise CliFailure(exc.code, exc.message) from exc
    provider = _repository_fetch_provider(args)
    adapter = FilesystemRepositoryReparentAdapter(
        resolver=lambda selection: resolve_repository_lineage(selection, provider)
    )
    try:
        plan = adapter.plan(Path(args.project), prospective)
        value = plan.to_dict()
        value["repository_fetch_deadline"] = provider.deadline_evidence
        if getattr(args, "apply", False):
            value["applied"] = adapter.apply(Path(args.project), plan)
            value["mode"] = "applied"
        return value
    except RepositoryReparentError as exc:
        raise CliFailure(exc.code, exc.message) from exc


def project_source_intelligence_from_args(args) -> dict[str, Any]:
    """Synchronize or check configured or explicit on-demand source intelligence."""

    try:
        project = discover_project(Path(args.path))
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    if project is None:
        raise CliFailure(
            "project.not_found", f"no {PROJECT_FILENAME} found from {args.path}"
        )
    try:
        validate_project_structure(project)
        command = args.source_intelligence_command
        if command not in {"sync", "check"}:
            raise CliFailure(
                "cli.usage", "a project source-intelligence command is required"
            )
        policy = project.definition.source_intelligence
        on_demand = bool(getattr(args, "on_demand", False))
        if policy.provider_id == "none" and not on_demand:
            raise CliFailure(
                "project.source_intelligence_disabled",
                "project source intelligence explicitly selects provider 'none'; "
                f"run 'litai project source-intelligence {command} --on-demand' "
                "for a one-invocation derived index without changing automatic "
                "project policy, or reconfigure the project with "
                "'--source-intelligence-provider codegraph-cli' to enable automatic "
                "indexing",
            )
        effective_policy = on_demand_codegraph_policy(policy) if on_demand else policy
        provider = CodeGraphProjectSourceIntelligence(
            effective_policy,
            binary=getattr(args, "binary", None),
        )
        mode = policy.mode_for(SourceIntelligenceStage.PROJECT_MAINTENANCE)
        if policy.provider_id == "none":
            observation = (
                provider.sync_on_demand(project.root)
                if command == "sync"
                else provider.check(project.root)
            )
            return {
                "schema": "literate-ai/source-intelligence-on-demand-result@1",
                "operation": command,
                "on_demand": True,
                "configured_provider_id": policy.provider_id,
                "effective_provider_id": effective_policy.provider_id,
                "effective_command": provider.effective_command,
                "required_minimum_version": effective_policy.minimum_version,
                "policy_unchanged": True,
                "automatic_stages": {
                    stage.value: policy.mode_for(stage).value
                    for stage in SourceIntelligenceStage
                },
                "lifecycle_receipt": False,
                "status": SourceIntelligenceStageStatus(
                    SourceIntelligenceStage.PROJECT_MAINTENANCE,
                    mode,
                    "off",
                    policy.provider_id,
                ).to_dict(),
                "observation": observation,
            }
        observation = (
            provider.sync(project.root)
            if command == "sync"
            else provider.check(project.root)
        )
        return {
            "schema": "literate-ai/source-intelligence-command-result@1",
            "status": SourceIntelligenceStageStatus(
                SourceIntelligenceStage.PROJECT_MAINTENANCE,
                mode,
                "current",
                policy.provider_id,
            ).to_dict(),
            "observation": observation,
        }
    except (ProjectError, ProjectSourceIntelligenceError) as exc:
        raise CliFailure(exc.code, exc.message) from exc


def project_layout_from_args(args) -> dict[str, Any]:
    """Dispatch read-only inspection and explicitly acknowledged placement."""
    from literate_ai.adapters.derived_layout_migration import (
        apply_derived_layout_migration,
        has_derived_migration_journal,
        has_stray_top_level_litai_files,
        is_legacy_derived_root_project,
        plan_derived_layout_migration,
        recover_derived_layout_migration,
    )
    from literate_ai.adapters.project_layout_migration import (
        _RECORDS as _LEGACY_RETAINED_RECORDS,
    )
    from literate_ai.adapters.project_layout_migration import (
        apply_legacy_layout_migration,
        plan_legacy_layout_migration,
        recover_legacy_layout_migration,
    )
    from literate_ai.adapters.project_layout_planning import (
        ProjectLayoutPlanError,
        plan_project_layout,
    )

    def _use_derived_full_migration(target: Path) -> bool:
        if (
            getattr(args, "rewrite_reference", None)
            or getattr(args, "place_forward_skills", False)
            or getattr(args, "place_imported_catalogs", False)
            or getattr(args, "place_release_policy", False)
        ):
            return False
        if has_stray_top_level_litai_files(target):
            return True
        if not is_legacy_derived_root_project(target):
            return False
        snapshot = ProjectConfigurationStore.discover(target)
        if snapshot is None:
            return False
        return not all(
            (snapshot.root / record).is_file() for record in _LEGACY_RETAINED_RECORDS
        )

    positional = getattr(args, "path", None)
    flag = getattr(args, "project", None)
    if positional is not None and flag is not None:
        if Path(positional).resolve() != Path(flag).resolve():
            raise CliFailure(
                "cli.usage",
                "conflicting positional path and --project arguments",
            )
        resolved_project = flag
    elif positional is not None:
        resolved_project = positional
    elif flag is not None:
        resolved_project = flag
    else:
        resolved_project = "."
    args.project = resolved_project

    try:
        project = Path(args.project)
        if args.layout_command in {"renew", "finalize"}:
            framework_scope = bool(getattr(args, "place_framework_authority", False))
            catalog_scope = bool(getattr(args, "place_imported_catalogs", False))
            if framework_scope == catalog_scope or any(
                getattr(args, name, False)
                for name in (
                    "rewrite_reference",
                    "place_forward_skills",
                    "place_release_policy",
                )
            ):
                raise ProjectLayoutPlanError(
                    "framework_scope_conflict",
                    "select exactly one original Component placement scope",
                )
            if (
                framework_scope
                and getattr(args, "successor_plan_identity", None) is not None
            ):
                raise ProjectLayoutPlanError(
                    "framework_scope_conflict",
                    "successor identity belongs to the catalog Component scope",
                )
            if args.layout_command == "finalize":
                from .layout_component_commands import finalize_layout_from_args

                return finalize_layout_from_args(args)
            if catalog_scope:
                from .layout_component_commands import renew_catalog_from_args

                return renew_catalog_from_args(args)
        if getattr(args, "place_framework_authority", False):
            if getattr(args, "successor_plan_identity", None) is not None:
                raise ProjectLayoutPlanError(
                    "framework_scope_conflict",
                    "successor identity belongs to catalog recovery",
                )
            approved_references = tuple(getattr(args, "rewrite_reference", ()))
            if (
                approved_references
                and (
                    approved_references != ("litai/literate.release.json",)
                    or args.layout_command not in {"plan", "apply"}
                )
            ) or any(
                getattr(args, field, False)
                for field in (
                    "place_forward_skills",
                    "place_imported_catalogs",
                    "place_release_policy",
                )
            ):
                raise ProjectLayoutPlanError(
                    "framework_scope_conflict",
                    "framework authority scope cannot mix other placements",
                )
            from literate_ai._filesystem import require_safe_directory
            from literate_ai.adapters.project_layout_framework_ingress import (
                close_observed_framework_selection,
                read_existing_framework_authority,
            )
            from literate_ai.adapters.project_layout_framework_transaction import (
                apply_framework_authority,
                journal_path,
                recover_framework_authority,
            )

            if args.layout_command == "plan":
                if not args.migration:
                    raise ProjectLayoutPlanError(
                        "framework_scope_conflict",
                        "framework authority placement requires --migration",
                    )
                plan, selected = read_existing_framework_authority(
                    project,
                    **(
                        {"approved_references": approved_references}
                        if approved_references
                        else {}
                    ),
                )
                try:
                    return plan
                finally:
                    close_observed_framework_selection(selected)
            if not args.acknowledge:
                raise ProjectLayoutPlanError(
                    "acknowledgement_required",
                    "acknowledge the exact framework authority migration plan",
                )
            if args.layout_command == "renew":
                from .layout_framework_renewal import renew_framework_from_args

                return renew_framework_from_args(args)
            if args.layout_command == "recover":
                # Recovery owns exact original native facts, even while the
                # manifest is backed up. Do not reconstruct a live source owner.
                root = project.absolute()
                require_safe_directory(journal_path(root, args.plan_identity))
                with ProjectConfigurationStore.layout_lock(root):
                    return recover_framework_authority(root, args.plan_identity)
            snapshot = ProjectConfigurationStore.discover(project)
            if (
                snapshot is None
                or ProjectConfigurationStore.context(snapshot.root).framework_root
                != snapshot.root / "litai"
            ):
                raise ProjectLayoutPlanError(
                    "framework_migration_profile",
                    "framework authority requires existing contained project metadata",
                )
            with ProjectConfigurationStore.layout_lock(snapshot.root):
                plan, selected = read_existing_framework_authority(
                    snapshot.root,
                    **(
                        {"approved_references": approved_references}
                        if approved_references
                        else {}
                    ),
                )
                try:
                    return apply_framework_authority(selected, args.plan_identity)
                finally:
                    close_observed_framework_selection(selected)
        if args.layout_command == "apply":
            if _use_derived_full_migration(project):
                return apply_derived_layout_migration(
                    project,
                    args.plan_identity,
                    acknowledge=args.acknowledge,
                )
            return apply_legacy_layout_migration(
                project,
                args.plan_identity,
                acknowledge=args.acknowledge,
                references=tuple(args.rewrite_reference),
                place_forward_skills=args.place_forward_skills,
                place_imported_catalogs=args.place_imported_catalogs,
                place_release_policy=args.place_release_policy,
            )
        if args.layout_command == "recover":
            if has_derived_migration_journal(project):
                return recover_derived_layout_migration(
                    project, args.plan_identity, acknowledge=args.acknowledge
                )
            return recover_legacy_layout_migration(
                project,
                args.plan_identity,
                acknowledge=args.acknowledge,
                **(
                    {"successor_plan_identity": args.successor_plan_identity}
                    if getattr(args, "successor_plan_identity", None) is not None
                    else {}
                ),
            )
        if args.migration:
            if _use_derived_full_migration(project):
                return plan_derived_layout_migration(project)
            return plan_legacy_layout_migration(
                project,
                tuple(args.rewrite_reference),
                place_forward_skills=args.place_forward_skills,
                place_imported_catalogs=args.place_imported_catalogs,
                place_release_policy=args.place_release_policy,
            )
        if (
            args.rewrite_reference
            or args.place_forward_skills
            or args.place_imported_catalogs
            or args.place_release_policy
        ):
            raise ProjectLayoutPlanError(
                "reference_authority",
                "reference and Skill placement require --migration",
            )
        return plan_project_layout(project)
    except (ProjectLayoutPlanError, ProjectError, ProjectUpdateError) as exc:
        raise CliFailure(exc.code, str(exc)) from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise CliFailure(
            "project.layout.invalid",
            "project containment inputs could not be inspected safely",
        ) from exc


def agent_entrypoints_from_args(args) -> dict[str, Any]:
    """Audit owned delegates without changing source or adoption authority."""
    from literate_ai.adapters.agent_entrypoints import audit_agent_entrypoints

    try:
        project = discover_project(Path(args.path))
        if project is None:
            raise CliFailure("project.not_found", "no canonical project found")
        return audit_agent_entrypoints(project)
    except CliFailure:
        raise
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise CliFailure(
            "project.agent_entrypoints_invalid",
            "agent entry points could not be inspected",
        ) from exc


def parent_readme_from_args(args) -> dict[str, Any]:
    """Use the installed runtime to reconcile the selected project's README."""
    from literate_ai.adapters.parent_readme import (
        ParentReadmeError,
        parse_browser_urls,
        reconcile_parent_readme,
    )
    from literate_ai.adapters.repository_lineage import RepositoryLineageStoreError

    try:
        project = discover_project(Path(args.path))
        if project is None:
            raise CliFailure(
                "project.not_found", "no canonical project found from the selected path"
            )
        return reconcile_parent_readme(
            project.root,
            apply=args.apply,
            browser_urls=parse_browser_urls(args.browser_url),
        )
    except CliFailure:
        raise
    except ParentReadmeError as exc:
        raise CliFailure("project.parent_readme_invalid", str(exc)) from exc
    except (ProjectError, RepositoryLineageStoreError) as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise CliFailure(
            "project.parent_readme_invalid",
            "parent authority or README is unavailable or invalid",
        ) from exc


def documentation_review_from_args(args) -> dict[str, Any]:
    """Calculate or atomically record the validated current review marker."""

    try:
        selected = Path(args.path)
        if not getattr(args, "record", False):
            review = FilesystemProjectValidationAdapter().documentation_review(selected)
            if (
                getattr(args, "require_current", False)
                and review.get("state") != "current"
            ):
                raise CliFailure(
                    "project.documentation_authority_review_stale",
                    "Documentation authority is not current; review the changes and "
                    "record them with project documentation-review --record.",
                )
            return review
        return record_project_authority_review(selected)
    except ProjectInitializationError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except ProjectValidationError as exc:
        raise CliFailure(exc.code, exc.message) from exc


def documentation_update_from_args(args) -> dict[str, Any]:
    """Plan or explicitly apply bounded documentation reconciliation."""

    apply = bool(getattr(args, "apply", False))
    allow_model_egress = bool(getattr(args, "allow_model_egress", False))
    model = getattr(args, "model", None)
    if apply != allow_model_egress:
        raise CliFailure(
            "project.documentation_update_authorization_required",
            "documentation update application requires both --apply and "
            "--allow-model-egress",
        )
    if model is not None and not apply:
        raise CliFailure(
            "project.documentation_update_model_not_allowed",
            "--model is valid only with --apply and --allow-model-egress",
        )
    try:
        selected = Path(args.path)
        project = discover_project(selected)
        if project is None:
            raise CliFailure(
                "project.not_found", f"no {PROJECT_FILENAME} found from {selected}"
            )
        validator = FilesystemProjectValidationAdapter()
        validation = validator.validate(
            selected,
            require_authority_review=False,
            include_test_receipt=True,
            synchronize_source_intelligence=False,
        )
        review_value = validation.get("authority_review")
        if not isinstance(review_value, dict):
            raise DocumentationUpdateError(
                "project.documentation_update_failed",
                "project validation did not return documentation review evidence",
            )
        review = review_value
        receipt = validation.get("test_receipt", {})
        receipt_state = (
            str(receipt.get("state", "unknown"))
            if isinstance(receipt, dict)
            else "unknown"
        )
        if apply:
            from literate_ai.adapters.models import CodingCliTaskRunner

            post_review: dict[str, object] = {}

            def validate_documentation_result() -> dict[str, object]:
                post_review.update(validator.documentation_review(project.root))
                return post_review

            result = apply_documentation_update(
                project,
                review=review,
                receipt_state=receipt_state,
                authority=validation,
                task_runner=CodingCliTaskRunner(),
                model=model,
                validate_result=validate_documentation_result,
            )
            if not post_review:
                post_review.update(review)
            marker = result.get("marker")
            inventory = result.get("inventory")
            if not isinstance(marker, dict) or not isinstance(inventory, dict):
                raise DocumentationUpdateError(
                    "project.documentation_update_failed",
                    "documentation update did not return marker evidence",
                )
            marker.update(
                {
                    "after": post_review.get("state"),
                    "authority_identity": post_review.get("authority_identity"),
                    "expected_marker": post_review.get("expected_marker"),
                }
            )
            inventory.update(
                {
                    "authority_identity": post_review.get("authority_identity"),
                    "marker_state": post_review.get("state"),
                }
            )
            return result
        return plan_documentation_update(
            project, review=review, receipt_state=receipt_state
        )
    except (
        DocumentationUpdateError,
        ProjectError,
        ProjectValidationError,
        ValueError,
    ) as exc:
        if isinstance(exc, CliFailure):
            raise
        raise CliFailure(
            getattr(exc, "code", "project.documentation_update_failed"),
            getattr(exc, "message", str(exc)),
        ) from exc


def project_test_receipt_from_args(args) -> dict[str, Any]:
    """Update or verify the one configured, replaceable project test receipt."""

    if args.test_receipt_command == "verify-evidence":
        from .evidence_verification import verify_evidence_from_args

        return verify_evidence_from_args(args)
    if args.test_receipt_command == "require-current-evidence":
        from .evidence_verification import require_current_evidence_from_args

        return require_current_evidence_from_args(args)
    if args.test_receipt_command == "publish-evidence":
        from .evidence_publication import publish_evidence_from_args

        return publish_evidence_from_args(args)

    if args.test_receipt_command == "promote-retained":
        from literate_ai.adapters.readonly_authority import strict_readonly_authority

        with strict_readonly_authority():
            return _project_test_receipt_from_args(args)

    if args.test_receipt_command in {"run-retained", "update"}:
        from literate_ai.adapters.lifecycle_lock import (
            ProjectLifecycleLockError,
            project_lifecycle_lock,
        )

        try:
            project = discover_project(Path(args.project))
            if project is not None:
                with project_lifecycle_lock(
                    project.root, operation=f"test-receipt.{args.test_receipt_command}"
                ):
                    return _project_test_receipt_from_args(args)
        except (ProjectError, ProjectLifecycleLockError) as exc:
            raise CliFailure(exc.code, exc.message) from exc
    return _project_test_receipt_from_args(args)


def _project_test_receipt_from_args(args) -> dict[str, Any]:
    selected = Path(args.project)
    try:
        authority_options = (
            {"synchronize_source_intelligence": False}
            if args.test_receipt_command == "promote-retained"
            else {}
        )
        project_revision_identity = adapter_project_authority_identity(
            selected, **authority_options
        )
    except ProjectValidationError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    try:
        project = discover_project(selected)
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    if project is None:
        raise CliFailure(
            "project.not_found", f"no {PROJECT_FILENAME} found from {selected}"
        )
    try:
        if args.test_receipt_command == "run-retained":
            candidate = Path(args.candidate)
            evidence = (
                Path(args.evidence)
                if args.evidence is not None
                else candidate.with_name(f"{candidate.stem}.evidence.json")
            )
            report = (
                None
                if args.known_failure_report is None
                else load_known_failure_report(Path(args.known_failure_report))
            )
            try:
                harness_workspace_links = resolve_harness_workspace_links(
                    tuple(args.harness_workspace_link),
                    base=Path.cwd(),
                    project_root=project.root,
                )
            except HarnessWorkspaceError as exc:
                raise CliFailure(exc.code, exc.message) from exc
            execution_worker, worker_catalog_identity = (
                _select_retained_execution_worker(args, project.root)
            )
            return run_retained_harness_receipt(
                project,
                candidate_path=candidate,
                evidence_path=evidence,
                worker_id=args.worker_id,
                timeout_seconds=args.timeout_seconds,
                known_failure_report=report,
                harness_workspace_links=harness_workspace_links,
                execution_worker=execution_worker,
                worker_catalog_identity=worker_catalog_identity,
            )
        if args.test_receipt_command == "promote-retained":
            from literate_ai.contracts.projects import StandardProjectLifecycleDriver

            from .rebuild import _resolve_standard_binding
            from .retained_project import promote_retained_receipt_from_args

            driver = project.definition.lifecycle_driver
            if not isinstance(driver, StandardProjectLifecycleDriver):
                raise CliFailure(
                    "retained_project.standard_required",
                    "Retained-project promotion requires the Standard lifecycle",
                )
            return promote_retained_receipt_from_args(
                project, _resolve_standard_binding(driver), args
            )
        if args.test_receipt_command == "update":
            return update_project_test_receipt(
                project,
                Path(args.candidate),
                project_revision_identity=project_revision_identity,
            )
        if args.test_receipt_command == "check":
            return check_project_test_receipt(
                project,
                Path(args.candidate),
                project_revision_identity=project_revision_identity,
            )
        if args.test_receipt_command == "require-current":
            try:
                return require_current_project_test_receipt(
                    project, project_revision_identity=project_revision_identity
                )
            except ProjectError as exc:
                if exc.code != "project.test_receipt_stale":
                    raise
                base_stale = exc
            try:
                locked_revision = current_rebuild_project_authority_identity(
                    project, project_revision_identity
                )
            except ProjectComponentLockSetError:
                assert base_stale is not None
                raise base_stale from None
            return require_current_project_test_receipt(
                project, project_revision_identity=locked_revision
            )
    except (
        ProjectError,
        ProjectComponentLockSetError,
        RetainedHarnessReceiptError,
    ) as exc:
        raise CliFailure(
            exc.code,
            exc.message,
            message_limit=(
                HARNESS_DIAGNOSTIC_CHARS + CLI_ERROR_MESSAGE_CHARS
                if args.test_receipt_command == "run-retained"
                and exc.code
                in {
                    "project.convert_ci_failed",
                    "project.convert_legacy_gate_failed",
                }
                else CLI_ERROR_MESSAGE_CHARS * 64
            ),
        ) from exc
    raise CliFailure("cli.usage", "a project test-receipt command is required")


def _select_retained_execution_worker(
    args: Any, project_root: Path
) -> tuple[ExecutionWorker | None, ContentIdentity | None]:
    """Resolve a non-local retained label to one exact supported SSH worker."""

    if args.worker_id == "local":
        return None, None
    try:
        configuration = resolve_worker_config_path(
            explicit=args.worker_config,
            project_root=project_root,
        )
        catalog = load_execution_worker_catalog(configuration)
        worker = catalog.worker(args.worker_id)
    except (ExecutionDispatchAdapterError, UserAssetPathError) as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except ContractValidationError as exc:
        raise CliFailure(
            "retained_receipt.worker_unknown",
            f"no exact configured worker matches {args.worker_id!r}",
        ) from exc
    if not worker.is_remote:
        raise CliFailure(
            "retained_receipt.worker_kind_unsupported",
            "run-retained supports only local execution or a configured SSH worker",
        )
    if worker.requirements.os_family == "windows":
        raise CliFailure(
            "retained_receipt.worker_os_unsupported",
            "run-retained remote execution does not yet support Windows workers",
        )
    if worker.requirements.os_family not in {"linux", "macos"}:
        raise CliFailure(
            "retained_receipt.worker_os_unsupported",
            "run-retained requires an SSH worker with an explicit POSIX OS",
        )
    return worker, catalog.identity


def project_peer_work_from_args(args) -> dict[str, Any]:
    """Survey, mark, collect peer branches/worktrees, or manage GitHub issue work."""

    from literate_ai.adapters.issue_work_ownership import (
        IssueWorkOwnershipError,
        run_issue_work,
    )
    from literate_ai.adapters.peer_work import (
        PeerWorkError,
        garbage_collect_peer_work,
        mark_branch_lifecycle,
        survey_peer_work,
    )

    try:
        action = getattr(args, "peer_work_action", None)
        path = args.path
        if action not in {None, "status", "survey", "mark", "gc", "issue-work"}:
            if path != ".":
                raise CliFailure("cli.usage", "peer-work accepts only one path")
            path, action = action, None
        issue_work_flags_present = any(
            (
                getattr(args, "issue", None) is not None,
                getattr(args, "issue_action", None) is not None,
                getattr(args, "collaborator", None) is not None,
                getattr(args, "to_member", None) is not None,
                bool(getattr(args, "authorize_external_write", False)),
            )
        )
        if action == "issue-work":
            if getattr(args, "actor", None) is not None:
                raise CliFailure(
                    "project.issue_work_actor_not_allowed",
                    "issue-work resolves identity from the authenticated GitHub "
                    "account; --actor is not accepted",
                )
            if any(
                (
                    getattr(args, "when", None) is not None,
                    getattr(args, "state", None) is not None,
                    getattr(args, "branch", None) is not None,
                    getattr(args, "reason", None) is not None,
                    bool(getattr(args, "push", False)),
                    bool(getattr(args, "apply", False)),
                    bool(getattr(args, "authorize_delete", False)),
                )
            ):
                raise CliFailure(
                    "cli.usage",
                    "peer-work issue-work does not accept survey, mark, or gc options",
                )
            issue_number = getattr(args, "issue", None)
            if issue_number is None:
                raise CliFailure(
                    "cli.usage",
                    "peer-work issue-work requires --issue NUMBER",
                )
            return run_issue_work(
                Path(path),
                action=getattr(args, "issue_action", None) or "check",
                issue_number=issue_number,
                collaborator=getattr(args, "collaborator", None),
                to_member=getattr(args, "to_member", None),
                authorize_external_write=bool(
                    getattr(args, "authorize_external_write", False)
                ),
            )
        if issue_work_flags_present:
            raise CliFailure(
                "cli.usage",
                "--issue, --action, --collaborator, --to, and "
                "--authorize-external-write require peer-work issue-work",
            )
        if action == "mark":
            if not args.state or not args.branch or not args.actor:
                raise CliFailure(
                    "cli.usage",
                    "peer-work mark requires --state, --branch, and --actor",
                )
            return mark_branch_lifecycle(
                Path(path),
                state=args.state,
                branch=args.branch,
                actor=args.actor,
                reason=args.reason,
                push=args.push,
            )
        if action == "gc":
            return garbage_collect_peer_work(
                Path(path),
                apply=args.apply,
                authorize_delete=args.authorize_delete,
            )
        when = getattr(args, "when", None)
        if action in {"status", "survey"}:
            when = when or "start"
        if when is None:
            raise CliFailure("cli.usage", "a peer-work action or --when is required")
        return survey_peer_work(Path(path), when=when)
    except (PeerWorkError, IssueWorkOwnershipError) as exc:
        raise CliFailure(exc.code, exc.message) from None


def project_worktree_from_args(args) -> dict[str, Any]:
    """Manage canonical `.worktrees/` placement and audited legacy retirement."""

    from literate_ai.adapters.project_worktrees import (
        ProjectWorktreeError,
        create_project_worktree,
        enforce_no_peer_worktrees,
        resolve_project_worktree_location,
    )

    action = getattr(args, "worktree_action", None)
    if action == "discover":
        from literate_ai.adapters.project_worktree_discovery import (
            discover_project_worktrees,
        )

        try:
            discovered = discover_project_worktrees(
                Path(args.path), maximum_peer_entries=args.maximum_peer_entries
            )
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_discovery_invalid", str(exc)) from None
        return {
            **discovered.to_dict(),
            "discovery_identity": discovered.identity.uri,
        }
    if action == "create":
        try:
            created = create_project_worktree(
                Path(args.path),
                purpose=args.purpose,
                branch_or_revision=args.ref,
                new_branch=args.branch,
                detach=bool(args.detach),
            )
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_create_failed", str(exc)) from None
        return {
            **created.to_dict(),
            "created_identity": created.identity.uri,
        }
    if action == "enforce-placement":
        try:
            return enforce_no_peer_worktrees(
                Path(args.path), maximum_peer_entries=args.maximum_peer_entries
            )
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_placement_violated", str(exc)) from None
    if action == "audit":
        from literate_ai.adapters.project_worktree_audit import audit_project_worktree
        from literate_ai.adapters.project_worktree_audit_journal import (
            record_worktree_audit_inputs,
        )

        try:
            audited = audit_project_worktree(
                Path(args.path),
                Path(args.checkout),
                target_branch=args.target_branch,
            )
            journal_event = None
            if args.journal_root:
                stored = record_worktree_audit_inputs(
                    audited.prepared_inputs, Path(args.journal_root)
                )
                journal_event = stored.event_identity.uri
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_audit_failed", str(exc)) from None
        result = {
            **audited.report.to_dict(),
            "audit_identity": audited.identity.uri,
        }
        if journal_event is not None:
            result["journal_event_identity"] = journal_event
        return result
    if action == "migrate":
        from literate_ai.adapters.project_worktree_migration import (
            initialize_worktree_migration,
        )

        try:
            summary = initialize_worktree_migration(
                Path(args.path),
                Path(args.journal_root),
                maximum_peer_entries=args.maximum_peer_entries,
                target_branch=args.target_branch,
                include_project_worktrees=bool(args.include_project_worktrees),
            )
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_migration_failed", str(exc)) from None
        return summary.to_dict()
    if action == "dispose":
        from literate_ai.adapters.project_worktree_migration import (
            ItemDisposition,
            record_worktree_disposition,
        )

        items: list[ItemDisposition] = []
        if args.dispositions_file:
            try:
                raw_items = json.loads(
                    Path(args.dispositions_file).read_text(encoding="utf-8")
                )
                if not isinstance(raw_items, list):
                    raise ValueError("dispositions file must contain a JSON array")
                for entry in raw_items:
                    if not isinstance(entry, dict):
                        raise ValueError("each item disposition must be a JSON object")
                    items.append(
                        ItemDisposition(
                            item_id=str(entry["item_id"]),
                            action=str(entry["action"]),
                            expected_digest=str(entry["expected_digest"]),
                            review_reference=entry.get("review_reference"),
                            retained_path=entry.get("retained_path"),
                            retained_digest=entry.get("retained_digest"),
                            rationale=entry.get("rationale"),
                        )
                    )
            except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
                raise CliFailure(
                    "project.worktree_disposition_invalid", str(exc)
                ) from None
        try:
            state = record_worktree_disposition(
                Path(args.path),
                Path(args.journal_root),
                Path(args.checkout),
                decision=args.decision,
                reviewer=args.reviewer,
                rationale=args.rationale,
                item_dispositions=items,
                target_branch=args.target_branch,
                retention_root=(
                    Path(args.retention_root) if args.retention_root else None
                ),
            )
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_disposition_failed", str(exc)) from None
        return state.to_dict()
    if action == "authorize":
        from literate_ai.adapters.project_worktree_migration import (
            authorize_worktree_removal,
        )

        try:
            state = authorize_worktree_removal(
                Path(args.path),
                Path(args.journal_root),
                Path(args.checkout),
                actor=args.actor,
                reason=args.reason,
                expected_audit_identity=args.audit_identity,
                expected_disposition_identity=args.disposition_identity,
            )
        except ProjectWorktreeError as exc:
            raise CliFailure(
                "project.worktree_authorization_failed", str(exc)
            ) from None
        return state.to_dict()
    if action == "retire":
        from literate_ai.adapters.project_worktree_migration import (
            retire_project_worktree,
        )

        try:
            state = retire_project_worktree(
                Path(args.path),
                Path(args.journal_root),
                Path(args.checkout),
            )
        except ProjectWorktreeError as exc:
            raise CliFailure("project.worktree_retirement_failed", str(exc)) from None
        return state.to_dict()
    if action == "report":
        from literate_ai.adapters.project_worktree_migration import (
            export_worktree_migration_report,
        )

        try:
            report = export_worktree_migration_report(
                Path(args.path),
                Path(args.journal_root),
                redact=not bool(args.no_redact),
            )
            if args.output:
                Path(args.output).write_text(
                    json.dumps(report, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
        except (OSError, ProjectWorktreeError) as exc:
            raise CliFailure("project.worktree_report_failed", str(exc)) from None
        return report
    if action != "location":
        raise CliFailure("cli.usage", "a project worktree action is required")
    try:
        location = resolve_project_worktree_location(Path(args.path))
    except ProjectWorktreeError as exc:
        raise CliFailure("project.worktree_location_invalid", str(exc)) from None
    return {
        **location.to_dict(),
        "location_identity": location.identity.uri,
        "placement_enforced": True,
    }


def project_tracker_from_args(args) -> dict[str, Any]:
    """Classify the issue tracker from Git remotes and name gh or glab."""

    from literate_ai.adapters.project_tracker import (
        ProjectTrackerError,
        inspect_project_tracker,
    )

    if getattr(args, "tracker_command", None) != "inspect":
        raise CliFailure("cli.usage", "a tracker command is required")
    try:
        return inspect_project_tracker(Path(args.path))
    except ProjectTrackerError as exc:
        raise CliFailure(exc.code, exc.message) from None


def project_guidance_from_args(args) -> dict[str, Any]:
    """Project configured policy into guidance for one operation."""

    from literate_ai.application.project_guidance import (
        ProjectGuidanceError,
        project_guidance,
    )

    try:
        return project_guidance(Path(args.path), operation=args.operation)
    except ProjectGuidanceError as exc:
        raise CliFailure(exc.code, exc.message) from None


def project_ci_plan_from_args(args) -> dict[str, Any]:
    """Detect test frameworks and emit a fail-closed shard/impact plan."""

    from literate_ai.ci_test_plan import CiTestPlanError, plan_ci_tests

    try:
        return plan_ci_tests(Path(args.path), mode=getattr(args, "mode", "compose"))
    except CiTestPlanError as exc:
        raise CliFailure(exc.code, exc.message) from None


def parent_checkout_from_args(args) -> dict[str, Any]:
    """Clone or update a parent repository under parents/<id>."""

    from literate_ai.adapters.parent_checkout import (
        ParentCheckoutError,
        checkout_parent,
    )

    if getattr(args, "parent_command", None) != "checkout":
        raise CliFailure("cli.usage", "a parent command is required")
    provider = _repository_fetch_provider(args)
    try:
        return checkout_parent(
            Path(args.project),
            args.source,
            deadline_policy=provider.deadline_policy,
            deadline_provenance=provider.deadline_provenance,
            deadline_field_provenance=provider.deadline_field_provenance,
        )
    except ParentCheckoutError as exc:
        raise CliFailure(exc.code, exc.message) from None


def project_ci_verify_from_args(args) -> dict[str, Any]:
    """Observe the base policy's native CI contract without executing jobs."""
    from literate_ai.adapters.native_ci import NativeCIError, verify_project_ci
    from literate_ai.adapters.original_project_adoption import (
        OriginalProjectAdoptionError,
    )

    try:
        return verify_project_ci(Path(args.path), pull_request=args.pr)
    except (NativeCIError, ProjectError, OriginalProjectAdoptionError) as exc:
        raise CliFailure(exc.code, exc.message) from exc


__all__ = [
    "agent_entrypoints_from_args",
    "PROJECT_INITIALIZATION_SCHEMA",
    "PROJECT_VALIDATION_SCHEMA",
    "documentation_review_from_args",
    "documentation_update_from_args",
    "init_project_from_args",
    "parent_checkout_from_args",
    "parent_readme_from_args",
    "project_ci_plan_from_args",
    "project_ci_verify_from_args",
    "project_guidance_from_args",
    "project_layout_from_args",
    "project_peer_work_from_args",
    "project_source_intelligence_from_args",
    "project_test_receipt_from_args",
    "project_tracker_from_args",
    "project_worktree_from_args",
    "validate_project_from_args",
    "update_project_from_args",
]
