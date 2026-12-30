"""CLI adapters for operator status, onboarding, and conversion authority."""

from __future__ import annotations

import os
import shlex
from argparse import Namespace
from pathlib import Path
from typing import Any

from literate_ai.adapters.conversion_authority import (
    ConversionAuthorityError,
    FilesystemConversionAuthorityStore,
    evidence_for_conversion_stage,
)
from literate_ai.adapters.lifecycle_lock import (
    ProjectLifecycleLockError,
    project_lifecycle_lock,
)
from literate_ai.adapters.operator_status import (
    OperatorStatusError,
    inspect_host_preflight,
    inspect_operator_status,
)
from literate_ai.adapters.project_initialization import (
    ProjectInitializationError,
    apply_init_flavor_defaults,
    detect_repo_flavors,
    plan_convert,
)
from literate_ai.application.intent_refinement import (
    IntentRefinementError,
    IntentRefinementService,
)
from literate_ai.application.operator_adoption import (
    OperatorAdoptionError,
    OperatorAdoptionService,
)
from literate_ai.contracts.intent_refinement import (
    DesignStatus,
    IntentRefinementRequest,
)
from literate_ai.contracts.operator_adoption import ConversionAuthorityStage
from literate_ai.projects import PROJECT_FILENAME, ProjectError, discover_project

from .errors import CLI_ERROR_MESSAGE_CHARS, CliFailure
from .project import init_project_from_args


def _translate_error(
    exc: Exception, *, message_limit: int = CLI_ERROR_MESSAGE_CHARS
) -> CliFailure:
    return CliFailure(
        getattr(exc, "code", "operator.invalid_input"),
        getattr(exc, "message", str(exc)),
        message_limit=message_limit,
    )


def operator_status_from_args(args: Namespace) -> dict[str, Any]:
    try:
        if args.command == "doctor":
            return {
                "schema": "literate-ai/operator-status@1",
                "view": "doctor",
                "project": None,
                "host": inspect_host_preflight(),
                "next_verb": "litai onboard create|adopt",
            }
        service = OperatorAdoptionService(
            status_reader=lambda: inspect_operator_status(
                Path(args.project), view=args.command
            )
        )
        return service.status()
    except (OperatorAdoptionError, OperatorStatusError) as exc:
        raise _translate_error(exc) from exc


def conversion_authority_from_args(args: Namespace) -> dict[str, Any]:
    if args.convert_stage_command != "show":
        project = discover_project(Path(args.project))
        if project is not None:
            try:
                with project_lifecycle_lock(
                    project.root, operation="convert-stage.advance"
                ):
                    return _conversion_authority_from_args(args)
            except ProjectLifecycleLockError as exc:
                raise _translate_error(exc) from exc
    return _conversion_authority_from_args(args)


def project_identity_from_args(args: Namespace) -> dict[str, Any]:
    from literate_ai.adapters.project_identity_migration import (
        apply_project_identity_migration,
        plan_project_identity_migration,
    )

    try:
        if args.apply:
            if not args.expected_plan_identity:
                raise CliFailure(
                    "project_identity.plan_required",
                    "apply requires the reviewed --expected-plan-identity",
                )
            return apply_project_identity_migration(
                Path(args.project),
                from_project_id=args.from_project_id,
                expected_plan_identity=args.expected_plan_identity,
                acknowledge=args.acknowledge,
            )
        return plan_project_identity_migration(
            Path(args.project), from_project_id=args.from_project_id
        )
    except CliFailure:
        raise
    except (ValueError, RuntimeError, OSError) as exc:
        raise _translate_error(exc) from exc


def retained_scope_from_args(args: Namespace) -> dict[str, Any]:
    from literate_ai.adapters.retained_scope_refresh import (
        apply_retained_scope_refresh,
        plan_retained_scope_refresh,
    )

    try:
        if args.apply:
            if not args.expected_plan_identity:
                raise CliFailure(
                    "retained_scope.plan_required",
                    "apply requires the reviewed --expected-plan-identity",
                )
            return apply_retained_scope_refresh(
                Path(args.project),
                expected_plan_identity=args.expected_plan_identity,
                acknowledge=args.acknowledge,
                run_component_baselines=bool(
                    getattr(args, "run_component_baselines", False)
                ),
            )
        return plan_retained_scope_refresh(Path(args.project))
    except CliFailure:
        raise
    except (ValueError, RuntimeError, OSError) as exc:
        raise _translate_error(exc) from exc


def retained_harness_from_args(args: Namespace) -> dict[str, Any]:
    from literate_ai.adapters.retained_harness_readmission import (
        apply_retained_harness_readmission,
        plan_retained_harness_readmission,
    )

    try:
        from .project import _select_retained_execution_worker

        worker, catalog_identity = _select_retained_execution_worker(
            args, Path(args.project).resolve()
        )
        raw_selection = getattr(args, "command_selection", None)
        selection_path = (
            Path(raw_selection).expanduser() if raw_selection is not None else None
        )
        renew_commands = tuple(getattr(args, "renew_command", ()) or ())
        has_renewal = selection_path is not None or bool(renew_commands)
        allow_host_execution = bool(getattr(args, "allow_host_execution", False))
        if (
            not args.apply
            and has_renewal
            and (
                args.acknowledge
                or args.expected_plan_identity is not None
                or allow_host_execution
            )
        ):
            raise CliFailure(
                "retained_harness.apply_flag_required",
                "--acknowledge, --expected-plan-identity, and --allow-host-execution "
                "are valid only with --apply",
            )
        if args.apply:
            if not args.expected_plan_identity:
                raise CliFailure(
                    "retained_harness.plan_required",
                    "apply requires the reviewed --expected-plan-identity",
                )
            return apply_retained_harness_readmission(
                Path(args.project),
                expected_plan_identity=args.expected_plan_identity,
                acknowledge=args.acknowledge,
                timeout_seconds=args.timeout_seconds,
                execution_worker=worker,
                worker_catalog_identity=catalog_identity,
                retained_stage_ids=tuple(args.retain_stage),
                command_selection_path=selection_path,
                renew_commands=renew_commands,
                allow_host_execution=allow_host_execution,
            )
        return plan_retained_harness_readmission(
            Path(args.project),
            execution_worker=worker,
            worker_catalog_identity=catalog_identity,
            timeout_seconds=args.timeout_seconds,
            retained_stage_ids=tuple(args.retain_stage),
            command_selection_path=selection_path,
            renew_commands=renew_commands,
        )
    except CliFailure:
        raise
    except (ValueError, RuntimeError, OSError) as exc:
        raise _translate_error(exc, message_limit=CLI_ERROR_MESSAGE_CHARS * 64) from exc


def relocate_implementation_from_args(args: Namespace) -> dict[str, Any]:
    from literate_ai.adapters.retained_relocation import (
        apply_relocate_implementation,
        plan_relocate_implementation,
        recover_relocate_implementation,
    )

    try:
        if getattr(args, "recover", False):
            if getattr(args, "apply", False):
                raise CliFailure(
                    "relocate.invalid_arguments",
                    "--recover and --apply cannot be combined",
                )
            return recover_relocate_implementation(
                Path(args.project),
                acknowledge=bool(getattr(args, "acknowledge", False)),
                allow_host_execution=bool(getattr(args, "allow_host_execution", False)),
            )
        positional_dir = getattr(args, "new_dir", None)
        option_dir = getattr(args, "implementation_directory", None)
        if (
            positional_dir is not None
            and option_dir is not None
            and positional_dir != option_dir
        ):
            raise CliFailure(
                "relocate.invalid_arguments",
                "positional NEW_DIR and --implementation-directory disagree",
            )
        implementation_directory = (
            option_dir if option_dir is not None else positional_dir
        )
        wrapper_component = getattr(args, "wrapper_component", None)
        if getattr(args, "apply", False):
            expected_plan_identity = getattr(args, "expected_plan_identity", None)
            if not expected_plan_identity:
                raise CliFailure(
                    "relocate.plan_required",
                    "apply requires the reviewed --expected-plan-identity",
                )
            return apply_relocate_implementation(
                Path(args.project),
                expected_plan_identity=expected_plan_identity,
                acknowledge=bool(getattr(args, "acknowledge", False)),
                allow_host_execution=bool(getattr(args, "allow_host_execution", False)),
                implementation_directory=implementation_directory,
                wrapper_component=wrapper_component,
            )
        return plan_relocate_implementation(
            Path(args.project),
            implementation_directory=implementation_directory,
            wrapper_component=wrapper_component,
        )
    except CliFailure:
        raise
    except (ValueError, RuntimeError, OSError) as exc:
        raise _translate_error(exc) from exc


def _conversion_authority_from_args(args: Namespace) -> dict[str, Any]:
    try:
        project = discover_project(Path(args.project))
        if project is None:
            raise CliFailure(
                "project.not_found", f"no {PROJECT_FILENAME} found from {args.project}"
            )
        store = FilesystemConversionAuthorityStore(project.root)
        current = store.load_optional()
        if current is None:
            raise ConversionAuthorityError(
                "conversion_authority.not_adopted",
                "project has no conversion authority; only adopted projects "
                "have stages",
            )
        if current.project_id != project.definition.project_id:
            raise ConversionAuthorityError(
                "conversion_authority.project_mismatch",
                "conversion authority identifies another project",
            )
        if args.convert_stage_command == "show":
            state = current
            operation = "show"
        else:
            stage = ConversionAuthorityStage(args.to)
            evidence = evidence_for_conversion_stage(project, stage)
            state = store.advance(stage, evidence_identities=evidence)
            operation = "advance"
        return {
            **state.to_dict(),
            "schema": "literate-ai/conversion-authority-command@1",
            "operation": operation,
            "project": str(project.root),
            "path": store.path.relative_to(project.root).as_posix(),
            "identity": state.identity.uri,
        }
    except CliFailure:
        raise
    except (ConversionAuthorityError, ProjectError, ValueError) as exc:
        raise _translate_error(exc) from exc


def _path_blockers(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_dir():
        return [
            {
                "code": "project.init_target_invalid",
                "detail": "target is not a directory",
            }
        ]
    blockers: list[dict[str, str]] = []
    for item in sorted(path.iterdir(), key=lambda candidate: candidate.name):
        if item.name == ".git" and item.is_dir() and not item.is_symlink():
            continue
        if item.name == "README.md" and item.is_file() and not item.is_symlink():
            continue
        blockers.append(
            {
                "code": "project.init_target_not_empty",
                "detail": f"existing entry requires adopt instead: {item.name}",
            }
        )
    return blockers


def _create_plan(args: Namespace) -> dict[str, Any]:
    path = Path(args.path).expanduser().resolve()
    blockers = _path_blockers(path)
    selectors = apply_init_flavor_defaults(tuple(args.flavors or ()))
    design = None
    if args.refine is not None:
        request_path = Path(args.refine)
        mission = request_path.read_text(encoding="utf-8")
        draft = IntentRefinementService().refine(
            IntentRefinementRequest(mission=mission, source=str(request_path))
        )
        design = draft.to_dict()
        if draft.status is not DesignStatus.COMPLETE:
            blockers.append(
                {
                    "code": "operator.onboard_design_incomplete",
                    "detail": "design refinement has unresolved blocking questions",
                }
            )
    return {
        "path": str(path),
        "writes": False,
        "apply_supported": not blockers,
        "blockers": blockers,
        "host": inspect_host_preflight(flavor_selectors=selectors),
        "initialization": {
            "project_id": args.project_id or path.name,
            "project_type": args.project_type or "application",
            "empty": bool(args.empty),
            "flavor_selectors": list(selectors),
            "source_intelligence_provider": args.source_intelligence_provider,
            "repository_from": args.repository_from,
        },
        "design_refinement": design,
        "landing_stage": None,
        "next_commands": [
            f"litai status --project {shlex.quote(os.fspath(path))}",
            f"litai verify {shlex.quote(os.fspath(path))}",
            f"litai rebuild --project {shlex.quote(os.fspath(path))}"
            " --allow-host-execution",
        ],
    }


def _adopt_plan(args: Namespace) -> dict[str, Any]:
    configured = Path(args.path).expanduser()
    if configured.is_symlink():
        raise ProjectInitializationError(
            "project.init_target_invalid",
            "convert target must be a direct project directory, not a symlink",
        )
    path = configured.resolve(strict=True)
    root_plan = getattr(args, "root_plan", None)
    implementation_directory = getattr(args, "implementation_directory", None)
    wrapper_component = getattr(args, "wrapper_component", None)
    conversion = plan_convert(
        path,
        default_branch=args.default_branch,
        **(
            {"root_plan": Path(root_plan).expanduser()} if root_plan is not None else {}
        ),
        implementation_directory=implementation_directory,
        wrapper_component=wrapper_component,
        explicit_build_command=getattr(args, "retained_build_command", None),
    )
    detected = detect_repo_flavors(path)
    selectors = apply_init_flavor_defaults(tuple(args.flavors or detected))
    readiness = conversion["readiness"]
    apply_supported = readiness == "ready" or (
        readiness == "blocked-missing-catalog" and bool(args.allow_unready)
    )
    blockers = [] if apply_supported else [readiness]
    refinement = conversion.get("root_refinement")
    if root_plan is not None:
        # Never route a refined request through the single-wrapper mutator.
        refinement_supported = bool(
            isinstance(refinement, dict) and refinement.get("apply_supported") is True
        )
        if not refinement_supported:
            blockers.extend(
                refinement["blockers"]
                if isinstance(refinement, dict)
                else ["monorepo.component_materialization_unavailable"]
            )
        if not args.run_baseline:
            blockers.append("monorepo.baseline_execution_required")
        apply_supported = (
            apply_supported and refinement_supported and bool(args.run_baseline)
        )
    source_layout_effect = (
        "quarantines existing root entries and relocates retained source "
        "under components/legacy-project-wrapper/implementation"
    )
    if "retained_placement" in conversion:
        placement = conversion["retained_placement"]
        if isinstance(placement, dict):
            collisions = placement.get("source_collisions", [])
            blockers.extend(
                {
                    "code": "retained-layout.source-collision",
                    "path": relative,
                }
                for relative in collisions
            )
            if collisions:
                apply_supported = False
            selected_impl = placement.get("implementation_directory")
            selected_wrapper = placement.get("wrapper_component")
            if selected_impl == ".":
                source_layout_effect = (
                    "retains original source at the repository root with an explicit "
                    f"framework ownership partition and wrapper at {selected_wrapper}"
                )
            else:
                source_layout_effect = (
                    "quarantines existing root entries and places retained source "
                    f"under {selected_impl} with wrapper at {selected_wrapper}"
                )
    initialization_summary: dict[str, Any] = {
        "project_id": args.project_id or path.name,
        "flavor_selectors": list(selectors),
        "run_baseline": bool(args.run_baseline),
        "allow_unready": bool(args.allow_unready),
        "repository_from": args.repository_from,
    }
    if implementation_directory is not None:
        initialization_summary["implementation_directory"] = implementation_directory
    if wrapper_component is not None:
        initialization_summary["wrapper_component"] = wrapper_component
    return {
        "path": str(path),
        "profile": "convert",
        "source_layout_effect": source_layout_effect,
        "writes": False,
        "apply_supported": apply_supported,
        "blockers": blockers,
        "host": inspect_host_preflight(flavor_selectors=selectors),
        "conversion": conversion,
        "initialization": initialization_summary,
        "landing_stage": "wrapped" if apply_supported else None,
        "next_commands": []
        if root_plan is not None
        else [
            f"litai status --project {shlex.quote(os.fspath(path))}",
            "litai project test-receipt run-retained CANDIDATE --project "
            + shlex.quote(os.fspath(path)),
            "litai project convert-stage advance --to retained --project "
            + shlex.quote(os.fspath(path)),
        ],
    }


def _init_namespace(args: Namespace, *, convert: bool) -> Namespace:
    return Namespace(
        path=args.path,
        project_id=args.project_id,
        profile="canonical",
        source_intelligence_provider=args.source_intelligence_provider,
        empty=bool(getattr(args, "empty", False)),
        project_type=getattr(args, "project_type", None),
        no_tool_bootstrap=False,
        flavors=list(args.flavors or ()),
        convert=convert,
        convert_plan=False,
        run_baseline=bool(getattr(args, "run_baseline", False)),
        baseline_timeout_seconds=getattr(args, "baseline_timeout_seconds", None),
        baseline_diagnostic_chars=getattr(args, "baseline_diagnostic_chars", None),
        harness_workspace_link=list(getattr(args, "harness_workspace_link", ())),
        retained_build_command=getattr(args, "retained_build_command", None),
        allow_unready=bool(getattr(args, "allow_unready", False)),
        repository_from=args.repository_from,
        default_branch=getattr(args, "default_branch", None),
        root_plan=getattr(args, "root_plan", None),
        implementation_directory=getattr(args, "implementation_directory", None),
        wrapper_component=getattr(args, "wrapper_component", None),
        agent_entrypoints=getattr(args, "agent_entrypoints", None),
        repository_fetch_total_seconds=getattr(
            args, "repository_fetch_total_seconds", None
        ),
        repository_fetch_no_progress_seconds=getattr(
            args, "repository_fetch_no_progress_seconds", None
        ),
        repository_fetch_connect_seconds=getattr(
            args, "repository_fetch_connect_seconds", None
        ),
    )


def onboard_from_args(args: Namespace) -> dict[str, Any]:
    mode = args.onboard_command
    if mode == "remove":
        from literate_ai.adapters.native_project_removal import (
            apply_native_project_removal,
            plan_native_project_removal,
        )

        try:
            options = {"source": args.source, "only": tuple(args.only)}
            if args.apply:
                return apply_native_project_removal(
                    Path(args.path).expanduser(),
                    expected=args.expect_plan,
                    acknowledge=args.acknowledge,
                    **options,
                )
            return plan_native_project_removal(Path(args.path).expanduser(), **options)
        except (OSError, ValueError, ProjectLifecycleLockError) as exc:
            # Removal may include the finite recovery argv after a partial Git
            # operation. Preserve that bounded diagnostic rather than truncating
            # the exact immutable source or selected paths.
            raise _translate_error(exc, message_limit=8192) from exc
    native = mode == "adopt" and getattr(args, "adoption_profile", "native") == "native"
    provider_delegate = getattr(args, "provider_delegate", None)
    native_plan: dict[str, object] = {}

    def plan_native() -> dict[str, Any]:
        from literate_ai.adapters.native_project_bootstrap import (
            plan_native_project_bootstrap,
        )

        conversion_options = (
            "flavors",
            "repository_from",
            "root_plan",
            "run_baseline",
            "allow_unready",
            "baseline_timeout_seconds",
            "baseline_diagnostic_chars",
            "harness_workspace_link",
            "retained_build_command",
        )
        if (
            any(getattr(args, key, None) for key in conversion_options)
            or getattr(args, "implementation_directory", None) is not None
            or getattr(args, "wrapper_component", None) is not None
            or getattr(args, "source_intelligence_provider", "none") != "none"
        ):
            raise OperatorAdoptionError(
                "operator.native_profile_options",
                "Generation/conversion options require --profile convert",
            )
        native_plan.clear()
        native_plan.update(
            plan_native_project_bootstrap(
                Path(args.path).expanduser(),
                project_id=args.project_id,
                default_branch=args.default_branch,
                provider_delegate=provider_delegate,
            )
        )
        planned = dict(native_plan)
        quoted = shlex.quote(str(planned["path"]))
        planned["next_commands"] = [
            f"litai status --project {quoted}",
            f"litai project validate {quoted}",
        ]
        return planned

    def apply_native() -> dict[str, Any]:
        from literate_ai.adapters.native_project_bootstrap import (
            apply_native_project_bootstrap,
        )

        return apply_native_project_bootstrap(
            Path(args.path).expanduser(),
            expected=str(native_plan["bootstrap_identity"]),
            acknowledge=bool(args.acknowledge),
            project_id=args.project_id,
            default_branch=args.default_branch,
            provider_delegate=provider_delegate,
        )

    builder = (
        plan_native
        if native
        else (
            (lambda: _create_plan(args))
            if mode == "create"
            else (lambda: _adopt_plan(args))
        )
    )
    try:
        if provider_delegate and not native:
            raise OperatorAdoptionError(
                "operator.provider_delegate_native_only",
                "--provider-delegate is only available for the native profile",
            )
        if not args.apply and (args.acknowledge or args.expect_plan is not None):
            raise OperatorAdoptionError(
                "operator.onboard_apply_flag_required",
                "--acknowledge and --expect-plan are valid only with --apply",
            )
        service = OperatorAdoptionService(
            status_reader=(
                (lambda: inspect_operator_status(Path(args.path), view="status"))
                if bool(args.apply)
                else None
            )
        )
        if not args.apply:
            return service.plan(mode, builder)

        green_guard_report: dict[str, Any] | None = None

        def run_green_guard_if_needed() -> None:
            nonlocal green_guard_report
            if mode != "adopt" or bool(getattr(args, "skip_green_guard", False)):
                return
            # `--profile convert --run-baseline` already runs harness baseline
            # verification with rollback evidence retention; guard native adoption
            # and non-baseline convert upfront before any mutation.
            if not native and bool(getattr(args, "run_baseline", False)):
                return
            from literate_ai.adapters.adoption_green_guard import (
                DEFAULT_GREEN_GUARD_TIMEOUT_SECONDS,
                AdoptionGreenGuardError,
                enforce_adoption_green_guard,
            )

            timeout_arg = getattr(args, "green_guard_timeout_seconds", None)
            timeout_seconds = (
                DEFAULT_GREEN_GUARD_TIMEOUT_SECONDS
                if timeout_arg is None
                else timeout_arg
            )
            try:
                green_guard_report = enforce_adoption_green_guard(
                    Path(args.path).expanduser().resolve(strict=True),
                    explicit_build_command=getattr(
                        args, "retained_build_command", None
                    ),
                    timeout_seconds=timeout_seconds,
                )
            except AdoptionGreenGuardError as exc:
                raise CliFailure(
                    exc.code,
                    exc.message,
                    message_limit=16_384,
                    details={"green_guard": exc.report},
                ) from exc

        def guarded_mutator() -> dict[str, Any]:
            run_green_guard_if_needed()
            if native:
                return apply_native()
            return init_project_from_args(
                _init_namespace(args, convert=mode == "adopt")
            )

        result = service.apply(
            mode,
            builder=builder,
            mutator=guarded_mutator,
            acknowledged=bool(args.acknowledge),
            expected_plan_identity=args.expect_plan,
        )
        if green_guard_report is not None:
            result["green_guard"] = green_guard_report
        try:
            result["status"] = service.status()
        except (OperatorAdoptionError, OperatorStatusError) as exc:
            # Initialization has already completed. Preserve that observable fact
            # rather than reporting the whole mutating command as if it rolled back.
            result["status"] = {
                "state": "unavailable-after-apply",
                "error": {
                    "code": getattr(exc, "code", "operator.status_unavailable"),
                    "message": getattr(exc, "message", str(exc)),
                },
            }
        return result
    except CliFailure:
        # The initialization owner already selected a finite diagnostic budget.
        raise
    except (
        IntentRefinementError,
        OperatorAdoptionError,
        OperatorStatusError,
        ProjectInitializationError,
        OSError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise _translate_error(exc) from exc


def human_operator_status_text(result: dict[str, Any]) -> str:
    project = result.get("project") or {}
    host = result.get("host") or {}
    conversion = project.get("conversion_authority") or {}
    coding = (host.get("coding_cli") or {}) if isinstance(host, dict) else {}
    tools = (host.get("host_tools") or {}) if isinstance(host, dict) else {}
    if result.get("view") == "doctor":
        paths = (host.get("paths") or {}) if isinstance(host, dict) else {}
        return "\n".join(
            (
                "Literate AI doctor",
                f"Host paths: {paths.get('state', 'unknown')}",
                "Host tools: "
                f"{'ready' if tools.get('ready') else 'attention required'}",
                f"Coding CLI: {coding.get('name', 'none')} "
                f"({coding.get('state', 'unknown')})",
                f"Next: {result.get('next_verb', 'unavailable')}",
                "",
            )
        )
    lines = [
        f"Literate AI {result.get('view', 'status')}: "
        f"{project.get('project_id', 'unknown')}",
        f"Project: {project.get('root', 'unknown')} ({project.get('kind', 'unknown')})",
        f"Authority: {(project.get('authority') or {}).get('state', 'unknown')}",
        f"Conversion stage: {conversion.get('stage', 'not-adopted')}",
        f"Locks: {(project.get('locks') or {}).get('state', 'unknown')}",
        f"Receipt: {(project.get('test_receipt') or {}).get('state', 'unknown')}",
        f"Host tools: {'ready' if tools.get('ready') else 'attention required'}",
        f"Coding CLI: {coding.get('name', 'none')} ({coding.get('state', 'unknown')})",
        f"Next: {result.get('next_verb', 'unavailable')}",
    ]
    delivery = result.get("native_delivery")
    handoff = delivery.get("handoff") if isinstance(delivery, dict) else None
    if isinstance(handoff, dict):
        lines.append(f"Start: {handoff.get('start', 'litai/SKILL.md')}")
        lines.append("Framework publication: unselected")
        evidence = handoff.get("evidence")
        evidence_state = (
            evidence.get("state") if isinstance(evidence, dict) else "absent"
        )
        lines.append(f"Native evidence: {evidence_state} (not release qualification)")
        for item in handoff.get("native_checks") or []:
            if not isinstance(item, dict):
                continue
            label = item.get("command") or item.get("path")
            if isinstance(label, str):
                lines.append(f"Native check: {label}")
    if not tools.get("ready"):
        lines.append(
            "Host readiness is separate from project authority; run litai doctor "
            "before building. Passing verify does not qualify the host toolchain."
        )
    return "\n".join(lines) + "\n"


def _format_external_files(
    external_files: list[object], *, empty_detail: str
) -> list[str]:
    if not external_files:
        return [f"External integration files: {empty_detail}"]
    lines = ["External integration files:"]
    for item in external_files:
        lines.append(f"  - {item}")
    return lines


def human_onboard_text(result: dict[str, Any]) -> str:
    if result.get("schema") == "literate-ai/native-project-removal@1":
        external = result.get("external_files")
        external_list = external if isinstance(external, list) else []
        retained = result.get("retained")
        retained_count = len(retained) if isinstance(retained, dict) else 0
        if result.get("state") == "removed":
            staged = result.get("staged_deletions")
            staged_count = len(staged) if isinstance(staged, list) else 0
            lines = [
                "Literate AI onboard remove: removed",
                f"Project: {result.get('root', 'unknown')}",
                f"Staged deletions: {staged_count} (not committed)",
                *_format_external_files(external_list, empty_detail="none"),
                f"Retained: {retained_count}",
                f"Runtime state: {result.get('runtime_state', 'preserved')}",
            ]
            return "\n".join(lines) + "\n"
        selected = result.get("selected")
        selected_count = len(selected) if isinstance(selected, dict) else 0
        plan_id = result.get("plan_identity", "unknown")
        lines = [
            "Literate AI onboard remove: plan",
            f"Project: {result.get('root', 'unknown')}",
            f"Plan: {plan_id}",
            "Effect: "
            f"{result.get('effect', 'stage-only-owned-deletions-without-commit')}",
            f"Selected deletions: {selected_count}",
            *_format_external_files(external_list, empty_detail="none"),
            f"Retained: {retained_count}",
            "Review this plan, then rerun with --apply --acknowledge "
            f"--expect-plan {plan_id}.",
        ]
        return "\n".join(lines) + "\n"

    plan = result.get("plan") if result.get("applied") else result
    if not isinstance(plan, dict):
        plan = {}
    plan_id = plan.get("plan_identity", "unknown")
    lines = [
        f"Literate AI onboard {plan.get('mode', result.get('mode', 'unknown'))}: "
        + ("applied" if result.get("applied") else "plan"),
        f"Project: {plan.get('path', 'unknown')}",
        f"Plan: {plan_id}",
    ]
    if plan.get("profile") == "literate-ai/native-project-bootstrap@1":
        lines.append(
            "Profile: native (in-place; preserves native source, build, tests and CI)"
        )
    elif plan.get("mode") == "adopt" and "conversion" in plan:
        effect = plan.get(
            "source_layout_effect",
            "quarantines existing root entries and relocates retained source "
            "under components/legacy-project-wrapper/implementation",
        )
        lines.append(f"Profile: convert ({effect})")
    lines.append(f"Landing stage: {plan.get('landing_stage') or 'created-project'}")
    if "external_files" in plan and isinstance(plan["external_files"], list):
        lines.extend(
            _format_external_files(
                plan["external_files"], empty_detail="none (writes stay under litai/)"
            )
        )
    blockers = plan.get("blockers") or []
    if blockers:
        lines.append(f"Blockers: {len(blockers)}")
    if not result.get("applied"):
        if isinstance(plan_id, str) and plan_id != "unknown":
            lines.append(
                "Review this plan, then rerun with --apply --acknowledge "
                f"--expect-plan {plan_id}."
            )
        else:
            lines.append("Review this plan, then rerun with --apply --acknowledge.")
    for command in plan.get("next_commands") or []:
        lines.append(f"Next: {command}")
    return "\n".join(lines) + "\n"


def human_conversion_authority_text(result: dict[str, Any]) -> str:
    return (
        f"Conversion authority: {result.get('stage')} "
        f"({result.get('release_authority')})\n"
        f"Evidence: {len(result.get('evidence_identities') or [])} identity(s)\n"
    )


__all__ = [
    "conversion_authority_from_args",
    "human_conversion_authority_text",
    "human_onboard_text",
    "human_operator_status_text",
    "onboard_from_args",
    "operator_status_from_args",
]
